// ─── Smoke-harness PLAYTEST mode: a script of Minecraft commands and a few directives, run in the REAL client. ───
// Driven by ClientBootSmokeTest (-Dsmokeharness.testmode=playtest -Dsmokeharness.playtest=<file.playtest>), one
// line at a time on the client tick: a line finishes before the next starts, and a wait never blocks the render
// thread. The grammar is tools/playtest-lint.py's (which checks a script without Minecraft); the runner reports
//   PLAYTEST: STEP <n> <name>: PASS|FAIL -- <detail>      per step
//   PLAYTEST: PASS|FAIL -- <k>/<n> steps                   at the end
// and writes <out>/playtest-result.json (rewritten at every step end) and the screenshots beside it.
//
// The carrier builds this file for every Minecraft version through the rename tables (tools/gatec-carrier.py), so it
// keeps to APIs that are stable across 1.21.1..26.x. What moved between versions -- the GUI's private state (chat,
// titles, boss bars, subtitles), the raw input callbacks, the sound listener interface, log4j's appender -- is reached
// by reflection on Mojang's names (NeoForge runs with them), and a kind that cannot be observed on a version FAILs
// naming what was missing instead of passing silently.
package com.forgeupgrade.smokeharness;

import java.io.IOException;
import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.InvocationHandler;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.lang.reflect.Proxy;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardCopyOption;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.Deque;
import java.util.IdentityHashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.function.Consumer;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import com.google.gson.GsonBuilder;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.mojang.blaze3d.platform.InputConstants;
import com.mojang.brigadier.StringReader;
import net.minecraft.client.KeyMapping;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.components.AbstractWidget;
import net.minecraft.client.gui.components.events.GuiEventListener;
import net.minecraft.client.gui.screens.DeathScreen;
import net.minecraft.client.gui.screens.Screen;
import net.minecraft.client.resources.sounds.SoundInstance;
import net.minecraft.client.server.IntegratedServer;
import net.minecraft.commands.CommandSource;
import net.minecraft.commands.CommandSourceStack;
import net.minecraft.commands.arguments.EntityArgument;
import net.minecraft.core.registries.Registries;
import net.minecraft.network.chat.Component;
import net.minecraft.network.chat.contents.TranslatableContents;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.EntityType;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.level.levelgen.WorldDimensions;
import net.minecraft.world.level.levelgen.presets.WorldPresets;
import net.minecraft.world.phys.EntityHitResult;
import net.minecraft.world.phys.HitResult;
import net.minecraft.world.phys.Vec3;

final class PlaytestRunner {
    static final String TAG = "PLAYTEST";
    private static final org.slf4j.Logger LOG = com.mojang.logging.LogUtils.getLogger();
    private static final int DEFAULT_EXPECT_TICKS = 200;     // 10 s
    private static final int DEFAULT_KEY_HOLD = 2;
    private static final int COMMAND_TIMEOUT_TICKS = 200;
    private static final int RECENT = 8;

    private static void say(String line) {
        LOG.info(line);
    }

    // ═══════════════════════════════════════════════════════════════════════════════════ the script
    static final class ScriptError extends Exception {
        ScriptError(int line, String msg) { super("line " + line + ": " + msg); }
    }

    static final class Step {
        final int n;
        final String name;
        final List<Op> ops = new ArrayList<>();
        String intent = "";
        Step(int n, String name) { this.n = n; this.name = name; }
    }

    final Path script;
    final Path out;
    String intent = "";
    boolean continueOnFail = false;
    boolean flat = true;
    boolean structures = false;  // "@world flat structures": the flat preset's villages and strongholds (off by default:
                                 // a clean field near spawn); a normal world always has them
    long seed = 0L;
    final List<Pattern> globalAllow = new ArrayList<>();
    final List<Step> steps = new ArrayList<>();
    boolean mentionsImmediateRespawn = false;

    private PlaytestRunner(Path script, Path out) {
        this.script = script;
        this.out = out;
    }

    /** Parse the script; a syntax error throws (the run FAILs before a world is made). */
    static PlaytestRunner load(String scriptPath, String outDir, Path gameDir) throws IOException, ScriptError {
        Path p = Paths.get(scriptPath).toAbsolutePath();
        String base = p.getFileName().toString().replaceFirst("\\.[^.]*$", "");
        Path o = outDir != null && !outDir.isBlank() ? Paths.get(outDir).toAbsolutePath()
            : gameDir.resolve("playtest").resolve(base).toAbsolutePath();
        PlaytestRunner r = new PlaytestRunner(p, o);
        r.parse(Files.readAllLines(p, StandardCharsets.UTF_8));
        return r;
    }

    /** The script could not be read or parsed: write a FAIL result where the runner would have, so a runner reads it. */
    static Path failEarly(String scriptPath, String outDir, Path gameDir, String why) {
        String sp = scriptPath == null ? "" : scriptPath;
        String base = sp.isEmpty() ? "playtest" : Paths.get(sp).getFileName().toString().replaceFirst("\\.[^.]*$", "");
        Path o = outDir != null && !outDir.isBlank() ? Paths.get(outDir).toAbsolutePath()
            : gameDir.resolve("playtest").resolve(base).toAbsolutePath();
        try {
            Files.createDirectories(o);
            JsonObject root = new JsonObject();
            root.addProperty("script", sp);
            root.addProperty("intent", "");
            root.addProperty("verdict", "FAIL");
            root.addProperty("finished", true);
            root.addProperty("detail", why);
            root.add("steps", new JsonArray());
            root.add("events", new JsonArray());
            Files.write(o.resolve("playtest-result.json"),
                new GsonBuilder().setPrettyPrinting().disableHtmlEscaping().create().toJson(root).getBytes(StandardCharsets.UTF_8));
        } catch (Throwable t) {
            say(TAG + ": could not write playtest-result.json: " + t);
        }
        return o.resolve("playtest-result.json");
    }

    private static final Pattern DURATION = Pattern.compile("(\\d+(?:\\.\\d+)?)(t|s)");
    static final Set<String> KINDS = Set.of("sound", "subtitle", "chat", "title", "actionbar", "bossbar", "screen", "error");

    static int ticks(String d, int line) throws ScriptError {
        Matcher m = DURATION.matcher(d.trim());
        if (!m.matches()) throw new ScriptError(line, "a duration is <N>t (ticks) or <N>s (seconds), not '" + d + "'");
        double v = Double.parseDouble(m.group(1));
        return (int) Math.round(m.group(2).equals("s") ? v * 20.0 : v);
    }

    private static String unquote(String s) {
        s = s.trim();
        if (s.length() >= 2 && s.startsWith("\"") && s.endsWith("\"")) return s.substring(1, s.length() - 1);
        return s;
    }

    void parse(List<String> lines) throws ScriptError {
        Step cur = null;
        for (int i = 0; i < lines.size(); i++) {
            int no = i + 1;
            String raw = lines.get(i);
            if (i == 0 && raw.startsWith("﻿")) raw = raw.substring(1);
            String text = raw.trim();
            if (text.isEmpty() || text.startsWith("#")) continue;
            if (text.toLowerCase(Locale.ROOT).contains("immediaterespawn") || text.contains("immediate_respawn")) {
                mentionsImmediateRespawn = true;
            }
            if (!text.startsWith("@")) {
                if (cur == null) { cur = new Step(steps.size() + 1, "main"); steps.add(cur); }
                String cmd = text.startsWith("/") ? text.substring(1) : text;
                cur.ops.add(new CommandOp(no, text, cmd, false));
                continue;
            }
            int sp = text.indexOf(' ');
            String dir = (sp < 0 ? text : text.substring(0, sp)).toLowerCase(Locale.ROOT);
            String arg = sp < 0 ? "" : text.substring(sp + 1).trim();
            switch (dir) {
                case "@end" -> { return; }
                case "@intent" -> { if (cur == null) intent = arg; else cur.intent = arg; }
                case "@continue-on-fail" -> {
                    if (cur != null) throw new ScriptError(no, "@continue-on-fail belongs in the header, before the first step");
                    continueOnFail = true;
                }
                case "@world" -> {
                    if (cur != null) throw new ScriptError(no, "@world belongs in the header, before the first step");
                    for (String w : arg.split("\\s+")) {
                        if (w.isEmpty()) continue;
                        if (w.equals("flat")) flat = true;
                        else if (w.equals("structures")) structures = true;
                        else if (w.equals("normal") || w.equals("default")) flat = false;
                        else if (w.startsWith("seed=")) {
                            try { seed = Long.parseLong(w.substring(5)); } catch (NumberFormatException e) {
                                throw new ScriptError(no, "@world seed=<integer>, not '" + w + "'");
                            }
                        } else throw new ScriptError(no, "@world takes flat|normal, structures and seed=<n>, not '" + w + "'");
                    }
                }
                case "@repeat" -> {
                    if (cur == null) { cur = new Step(steps.size() + 1, "main"); steps.add(cur); }
                    List<String[]> body = new ArrayList<>();
                    int j = i + 1;
                    for (; j < lines.size(); j++) {
                        String t = lines.get(j).trim();
                        if (t.isEmpty() || t.startsWith("#")) continue;
                        String d = t.split("\\s+", 2)[0].toLowerCase(Locale.ROOT);
                        if (d.equals("@end-repeat")) break;
                        if (d.equals("@repeat") || d.equals("@step") || d.equals("@end") || d.equals("@world")
                                || d.equals("@continue-on-fail") || d.equals("@intent"))
                            throw new ScriptError(j + 1, d + " cannot be inside an @repeat block (close it with @end-repeat first)");
                        body.add(new String[]{String.valueOf(j + 1), t});
                    }
                    if (j >= lines.size()) throw new ScriptError(no, "@repeat without @end-repeat");
                    if (body.isEmpty()) throw new ScriptError(no, "@repeat with an empty block");
                    RepeatOp op = RepeatOp.parse(no, text, arg, body);
                    for (String[] b : body) bodyOp(Integer.parseInt(b[0]), b[1].replace("{it}", "00000000-0000-0000-0000-000000000000"));
                    cur.ops.add(op);
                    i = j;
                }
                case "@end-repeat" -> throw new ScriptError(no, "@end-repeat without @repeat");
                case "@step" -> {
                    if (arg.isEmpty()) throw new ScriptError(no, "@step needs a name");
                    cur = new Step(steps.size() + 1, arg);
                    steps.add(cur);
                }
                case "@allow" -> {
                    String[] a = arg.split("\\s+", 2);
                    if (a.length < 2 || !a[0].equals("error")) throw new ScriptError(no, "@allow error <regex>");
                    Pattern pt;
                    try { pt = Pattern.compile(a[1]); } catch (Exception e) {
                        throw new ScriptError(no, "@allow error: bad regex: " + e.getMessage());
                    }
                    if (cur == null) globalAllow.add(pt);
                    else cur.ops.add(new AllowOp(no, text, pt));
                }
                default -> {
                    if (cur == null) { cur = new Step(steps.size() + 1, "main"); steps.add(cur); }
                    cur.ops.add(parseOp(no, text, dir, arg));
                }
            }
        }
    }

    /** One line of an @repeat block: a command, or a per-line directive. */
    static Op bodyOp(int no, String text) throws ScriptError {
        if (!text.startsWith("@")) return new CommandOp(no, text, text.startsWith("/") ? text.substring(1) : text, false);
        int sp = text.indexOf(' ');
        String dir = (sp < 0 ? text : text.substring(0, sp)).toLowerCase(Locale.ROOT);
        String arg = sp < 0 ? "" : text.substring(sp + 1).trim();
        if (dir.equals("@allow")) throw new ScriptError(no, "@allow cannot be inside an @repeat block (put it before)");
        return parseOp(no, text, dir, arg);
    }

    private static Op parseOp(int no, String text, String dir, String arg) throws ScriptError {
        switch (dir) {
            case "@assert": {
                if (arg.isEmpty()) throw new ScriptError(no, "@assert needs a command");
                return new CommandOp(no, text, arg.startsWith("/") ? arg.substring(1) : arg, true);
            }
            case "@wait":
                return new WaitOp(no, text, ticks(arg, no));
            case "@aim": {
                String[] a = arg.split("\\s+", 2);
                String rest = a.length > 1 ? a[1].trim() : "";
                switch (a[0]) {
                    case "entity":
                        if (rest.isEmpty()) throw new ScriptError(no, "@aim entity <type id or selector> [if-present]");
                        boolean ifPresent = rest.endsWith(" if-present");
                        AimOp op = new AimOp(no, text, "entity", ifPresent ? rest.substring(0, rest.length() - 11).trim() : rest, null);
                        op.ifPresent = ifPresent;
                        return op;
                    case "pos": {
                        String[] c = rest.split("\\s+");
                        if (c.length != 3) throw new ScriptError(no, "@aim pos <x> <y> <z>");
                        for (String x : c) coord(x, no);
                        return new AimOp(no, text, "pos", rest, c);
                    }
                    case "look": {
                        String[] c = rest.split("\\s+");
                        if (c.length != 2) throw new ScriptError(no, "@aim look <yaw> <pitch>");
                        for (String x : c) num(x, no);
                        return new AimOp(no, text, "look", rest, c);
                    }
                    default:
                        throw new ScriptError(no, "@aim entity|pos|look, not '" + a[0] + "'");
                }
            }
            case "@key": {
                String[] a = arg.split("\\s+");
                if (a.length == 0 || a[0].isEmpty()) throw new ScriptError(no, "@key <key.mapping.name> [hold <duration>]");
                int hold = DEFAULT_KEY_HOLD;
                if (a.length == 3 && a[1].equals("hold")) hold = Math.max(1, ticks(a[2], no));
                else if (a.length != 1) throw new ScriptError(no, "@key <key.mapping.name> [hold <duration>]");
                return new KeyOp(no, text, a[0], hold);
            }
            case "@click": {
                String[] a = arg.split("\\s+", 2);
                // a slot click may end in a modifier: `right` (the right mouse button: carrying a stack, it puts ONE
                // item down; on a stack, it picks up half) or `shift` (a shift-click: the stack moves across)
                String how = "left";
                if (a.length == 2 && (a[0].equals("slot") || a[0].equals("item"))) {
                    java.util.regex.Matcher mm = java.util.regex.Pattern.compile("^(.*?)\\s+(right|shift)$").matcher(a[1].trim());
                    if (mm.matches()) { how = mm.group(2); a[1] = mm.group(1); }
                }
                if (a.length == 2 && a[0].equals("slot")) {
                    try { return new ClickOp(no, text, Integer.parseInt(a[1].trim()), null, how); } catch (NumberFormatException e) {
                        throw new ScriptError(no, "@click slot <N> [right|shift]");
                    }
                }
                if (a.length == 2 && a[0].equals("button")) return new ClickOp(no, text, -1, unquote(a[1]), how);
                if (a.length == 2 && a[0].equals("item")) return new ClickOp(no, text, -2, unquote(a[1]), how);
                throw new ScriptError(no, "@click slot <N> [right|shift] | @click button \"<text>\" | @click item \"<name>\" [right|shift]");
            }
            case "@type": {
                String t = unquote(arg.trim());
                if (t.isEmpty()) throw new ScriptError(no, "@type \"<text>\"");
                return new TypeOp(no, text, t);
            }
            case "@expect": {
                String[] k = arg.split("\\s+", 2);
                if (k[0].equalsIgnoreCase("command")) return ExpectCommandOp.parse(no, text, k.length > 1 ? k[1] : "");
                return ExpectOp.parse(no, text, arg);
            }
            case "@shot": {
                if (!arg.matches("[A-Za-z0-9._-]+")) throw new ScriptError(no, "@shot <name> (letters, digits, . _ -)");
                return new ShotOp(no, text, arg);
            }
            case "@fight":
                return FightOp.parse(no, text, arg);
            case "@mine":
                return MineOp.parse(no, text, arg);
            case "@goto": {
                Matcher m = Pattern.compile("structure\\s+(#?[a-z0-9_.-]+:[a-z0-9_./-]+)(?:\\s+in\\s+([a-z0-9_.-]+:[a-z0-9_./-]+))?").matcher(arg);
                if (!m.matches()) throw new ScriptError(no, "@goto structure <id or #tag> [in <dimension>]");
                return new GotoOp(no, text, m.group(1), m.group(2) == null ? "minecraft:overworld" : m.group(2));
            }
            default:
                throw new ScriptError(no, "unknown directive " + dir + " (known: @intent @step @assert @wait @aim @key @click @type "
                    + "@expect @shot @fight @mine @goto @repeat @allow @world @continue-on-fail @end)");
        }
    }

    private static double num(String s, int no) throws ScriptError {
        try { return Double.parseDouble(s); } catch (NumberFormatException e) { throw new ScriptError(no, "not a number: " + s); }
    }

    private static void coord(String s, int no) throws ScriptError {
        if (s.startsWith("~")) { if (s.length() > 1) num(s.substring(1), no); } else num(s, no);
    }

    // ═══════════════════════════════════════════════════════════════════════════════════ the ops
    static final class Res {
        final boolean ok;
        final String detail;
        Res(boolean ok, String detail) { this.ok = ok; this.detail = detail; }
    }

    static Res pass(String d) { return new Res(true, d); }
    static Res fail(String d) { return new Res(false, d); }

    abstract static class Op {
        final int no;
        final String text;
        Op(int no, String text) { this.no = no; this.text = text; }
        /** Called once; may return a result at once (a one-tick op). */
        Res start(PlaytestRunner r, Minecraft mc) throws Exception { return null; }
        /** Called every tick after start until it returns a result. */
        abstract Res tick(PlaytestRunner r, Minecraft mc) throws Exception;
        /** Called once when the line ends by any road (pass, fail, a throw, the run's end): let go of what it holds. */
        void stop(PlaytestRunner r, Minecraft mc) { }
    }

    static final class AllowOp extends Op {
        final Pattern p;
        AllowOp(int no, String text, Pattern p) { super(no, text); this.p = p; }
        @Override Res start(PlaytestRunner r, Minecraft mc) { r.stepAllow.add(p); return pass("allowing errors matching /" + p.pattern() + "/"); }
        @Override Res tick(PlaytestRunner r, Minecraft mc) { return pass(""); }
    }

    static final class WaitOp extends Op {
        final int ticks;
        int t;
        WaitOp(int no, String text, int ticks) { super(no, text); this.ticks = ticks; }
        @Override Res start(PlaytestRunner r, Minecraft mc) { t = 0; return ticks <= 0 ? pass("waited 0 ticks") : null; }
        @Override Res tick(PlaytestRunner r, Minecraft mc) { return ++t >= ticks ? pass("waited " + ticks + " ticks") : null; }
    }

    /** A command's outcome on the integrated server: the result callback's verdict and what the command said. */
    static final class CmdResult {
        volatile Boolean success;      // null: the command reported no result
        volatile int value;
        final List<String> messages = Collections.synchronizedList(new ArrayList<>());
        String said() {
            synchronized (messages) { return messages.isEmpty() ? "" : String.join(" | ", messages); }
        }
    }

    /** Every 1.21 gamerule name and the id 1.21.11/26.x gave the same rule (read from the 26.3 server's GameRules; the
     *  1.21.10 names from its GameRules class; checked against 1.21.11's own world-upgrade fixer, which maps the same pairs). A command naming the old one is retried under the new id when it fails,
     *  so one script runs on every carrier version. doFireTick and allowFireTicksAwayFromPlayer have none: 26.x replaced
     *  them with a number (fire_spread_radius_around_player). tools/playtest-lint.py reads this table. */
    static final Map<String, String> RENAMED_GAMERULES = Map.ofEntries(
        Map.entry("mobGriefing", "mob_griefing"), Map.entry("keepInventory", "keep_inventory"),
        Map.entry("doMobSpawning", "spawn_mobs"), Map.entry("doMobLoot", "mob_drops"),
        Map.entry("projectilesCanBreakBlocks", "projectiles_can_break_blocks"),
        Map.entry("doTileDrops", "block_drops"), Map.entry("doEntityDrops", "entity_drops"),
        Map.entry("commandBlockOutput", "command_block_output"),
        Map.entry("naturalRegeneration", "natural_health_regeneration"),
        Map.entry("doDaylightCycle", "advance_time"), Map.entry("logAdminCommands", "log_admin_commands"),
        Map.entry("showDeathMessages", "show_death_messages"), Map.entry("randomTickSpeed", "random_tick_speed"),
        Map.entry("sendCommandFeedback", "send_command_feedback"),
        Map.entry("reducedDebugInfo", "reduced_debug_info"),
        Map.entry("spectatorsGenerateChunks", "spectators_generate_chunks"),
        Map.entry("spawnRadius", "respawn_radius"), Map.entry("disablePlayerMovementCheck", "player_movement_check"),
        Map.entry("disableElytraMovementCheck", "elytra_movement_check"),
        Map.entry("maxEntityCramming", "max_entity_cramming"), Map.entry("doWeatherCycle", "advance_weather"),
        Map.entry("doLimitedCrafting", "limited_crafting"),
        Map.entry("maxCommandChainLength", "max_command_sequence_length"),
        Map.entry("maxCommandForkCount", "max_command_forks"),
        Map.entry("commandModificationBlockLimit", "max_block_modifications"),
        Map.entry("announceAdvancements", "show_advancement_messages"), Map.entry("disableRaids", "raids"),
        Map.entry("doInsomnia", "spawn_phantoms"), Map.entry("doImmediateRespawn", "immediate_respawn"),
        Map.entry("playersNetherPortalDefaultDelay", "players_nether_portal_default_delay"),
        Map.entry("playersNetherPortalCreativeDelay", "players_nether_portal_creative_delay"),
        Map.entry("drowningDamage", "drowning_damage"), Map.entry("fallDamage", "fall_damage"),
        Map.entry("fireDamage", "fire_damage"), Map.entry("freezeDamage", "freeze_damage"),
        Map.entry("doPatrolSpawning", "spawn_patrols"), Map.entry("doTraderSpawning", "spawn_wandering_traders"),
        Map.entry("doWardenSpawning", "spawn_wardens"), Map.entry("forgiveDeadPlayers", "forgive_dead_players"),
        Map.entry("universalAnger", "universal_anger"),
        Map.entry("playersSleepingPercentage", "players_sleeping_percentage"),
        Map.entry("blockExplosionDropDecay", "block_explosion_drop_decay"),
        Map.entry("mobExplosionDropDecay", "mob_explosion_drop_decay"),
        Map.entry("tntExplosionDropDecay", "tnt_explosion_drop_decay"),
        Map.entry("snowAccumulationHeight", "max_snow_accumulation_height"),
        Map.entry("waterSourceConversion", "water_source_conversion"),
        Map.entry("lavaSourceConversion", "lava_source_conversion"),
        Map.entry("globalSoundEvents", "global_sound_events"), Map.entry("doVinesSpread", "spread_vines"),
        Map.entry("enderPearlsVanishOnDeath", "ender_pearls_vanish_on_death"),
        Map.entry("minecartMaxSpeed", "max_minecart_speed"), Map.entry("tntExplodes", "tnt_explodes"),
        Map.entry("locatorBar", "locator_bar"),
        Map.entry("allowEnteringNetherUsingPortals", "allow_entering_nether_using_portals"),
        Map.entry("spawnMonsters", "spawn_monsters"), Map.entry("commandBlocksEnabled", "command_blocks_work"),
        Map.entry("enableCommandBlocks", "command_blocks_work"),
        Map.entry("spawnerBlocksEnabled", "spawner_blocks_work"));

    /** The renamed rules whose meaning turned around (disableRaids true is raids false): the value is flipped. */
    static final java.util.Set<String> INVERTED_GAMERULES = java.util.Set.of("disableRaids", "disablePlayerMovementCheck",
        "disableElytraMovementCheck");

    /** The same gamerule command under the rule's newer id, or null when it names no renamed rule. */
    static String renamedGamerule(String cmd) {
        String[] t = cmd.trim().split("\\s+", 3);
        if (t.length < 2 || !t[0].equals("gamerule") || !RENAMED_GAMERULES.containsKey(t[1])) return null;
        String v = t.length > 2 ? t[2] : null;
        if (v != null && INVERTED_GAMERULES.contains(t[1]) && (v.equals("true") || v.equals("false")))
            v = v.equals("true") ? "false" : "true";
        return "gamerule minecraft:" + RENAMED_GAMERULES.get(t[1]) + (v != null ? " " + v : "");
    }

    static final class CommandOp extends Op {
        final String original;
        String cmd;
        final boolean isAssert;
        volatile CmdResult res;
        int waited;
        CommandOp(int no, String text, String cmd, boolean isAssert) { super(no, text); this.original = cmd; this.cmd = cmd; this.isAssert = isAssert; }
        @Override Res start(PlaytestRunner r, Minecraft mc) {
            res = null; waited = 0; cmd = original;
            r.runCommand(mc, cmd, x -> res = x);
            return null;
        }
        @Override Res tick(PlaytestRunner r, Minecraft mc) {
            CmdResult x = res;
            if (x == null) {
                return ++waited > COMMAND_TIMEOUT_TICKS ? fail("/" + cmd + ": no result from the server within "
                    + (COMMAND_TIMEOUT_TICKS / 20) + "s") : null;
            }
            String said = x.said();
            String renamed = cmd.equals(original) && !Boolean.TRUE.equals(x.success) ? renamedGamerule(original) : null;
            if (renamed != null) {                       // this version knows the rule by its newer id
                cmd = renamed; res = null; waited = 0;
                r.runCommand(mc, cmd, y -> res = y);
                return null;
            }
            if (x.success == null) {
                if (isAssert || !said.isEmpty()) {
                    return fail("/" + cmd + (said.isEmpty() ? ": nothing ran (no result)" : ": " + said));
                }
                return pass("/" + cmd + " (no result reported)");
            }
            if (!x.success) return fail("/" + cmd + " failed" + (said.isEmpty() ? "" : ": " + said));
            return pass("/" + cmd + " -> " + x.value + (said.isEmpty() ? "" : " (" + said + ")")
                + (cmd.equals(original) ? "" : " [renamed rule: /" + original + " is /" + cmd + " on this version]"));
        }
    }

    /** @goto structure X [in D]: travel only. Vanilla /locate finds the nearest X (a naturally generated one: a /place'd
     *  copy is never registered, so a mod's "inside the structure" checks would not fire there); the player is then put on
     *  the ground at its centre (spreadplayers finds the surface; under 120 in the Nether, so not on its roof). */
    static final class GotoOp extends Op {
        final String what, dim;
        volatile CmdResult res;
        int phase, waited, settled, pieceAsked;
        volatile int[] piece;
        String at = "", inside = "";
        static final Pattern COORDS = Pattern.compile("\\[(-?\\d+), ~, (-?\\d+)\\]");
        GotoOp(int no, String text, String what, String dim) { super(no, text); this.what = what; this.dim = dim; }
        @Override Res start(PlaytestRunner r, Minecraft mc) {
            phase = 0; waited = 0; settled = 0; pieceAsked = 0; piece = null; inside = ""; res = null;
            r.runCommand(mc, "execute in " + dim + " run locate structure " + what, x -> res = x);
            return null;
        }
        @Override Res tick(PlaytestRunner r, Minecraft mc) {
            CmdResult x = res;
            if (x == null) return ++waited > 20 * 60 ? fail("locate " + what + ": no answer from the server within 60s") : null;
            String said = x.said();
            if (phase == 0) {
                Matcher m = COORDS.matcher(said);
                if (!Boolean.TRUE.equals(x.success) || !m.find()) {
                    return fail("no " + what + " found in " + dim + (said.isEmpty() ? "" : ": " + said)
                        + " (a structure only worldgen places: a superflat overworld has villages and strongholds only)");
                }
                at = m.group(1) + ", " + m.group(2);
                String under = dim.endsWith("the_nether") ? " under 120" : "";
                phase = 1; waited = 0; res = null;
                r.runCommand(mc, "execute in " + dim + " run spreadplayers " + m.group(1) + " " + m.group(2) + " 0 1" + under + " false @s", y -> res = y);
                return null;
            }
            if (phase == 3) {                   // the tp into the structure's start piece
                if (!Boolean.TRUE.equals(x.success)) return fail("could not enter " + what + " at " + inside + ": " + said);
                if (++settled < 40) return null;
                return pass("inside " + what + " (its start piece, " + inside + ") in " + dim);
            }
            if (!Boolean.TRUE.equals(x.success)) {
                if (phase == 1) {               // no ground right there (an End island's edge): drop in from above, slowly
                    phase = 2; waited = 0; res = null;
                    String[] c = at.split(", ");
                    r.runCommand(mc, "effect give @s minecraft:slow_falling 30 0 true", y -> { });
                    r.runCommand(mc, "execute in " + dim + " run tp @s " + c[0] + " 120 " + c[1], y -> res = y);
                    return null;
                }
                return fail("could not reach " + what + " at [" + at + "]: " + said);
            }
            // arrived above it, its chunk loaded: now step INTO the structure -- a structure that is "discovered" by
            // standing in it counts only inside one of its pieces (measured: a Nether cavern hold under the surface
            // spreadplayers chose), so the player goes to the start piece's floor, the box the server itself records
            if (phase != 3 && pieceAsked == 0) {
                pieceAsked = 1;
                String[] c = at.split(", ");
                r.startPiece(mc, dim, what, Integer.parseInt(c[0]), Integer.parseInt(c[1]), b -> piece = b);
                return null;
            }
            if (pieceAsked == 1) {
                int[] b = piece;
                if (b == null) return ++waited > 200 ? fail("no answer about " + what + "'s pieces") : null;
                pieceAsked = 2;
                if (b.length == 3) {
                    inside = "[" + b[0] + ", " + b[1] + ", " + b[2] + "]";
                    phase = 3; settled = 0; waited = 0; res = null;
                    r.runCommand(mc, "execute in " + dim + " run tp @s " + b[0] + " " + b[1] + " " + b[2], y -> res = y);
                    return null;
                }
            }
            // no piece found (a structure the server keeps no start for at that chunk): stay on the ground above it
            if (++settled < 40) return null;
            return pass("at " + what + " [" + at + "] in " + dim + (phase == 2 ? " (dropped in from y 120)" : "")
                + " (on the ground above it: no start piece found there)");
        }
    }

    static final Pattern UUID_RX = Pattern.compile("[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}");

    static final class AimOp extends Op {
        final String how, arg;
        final String[] nums;
        volatile List<double[]> found;       // selector results from the server: {id, x, y, z}
        volatile String serverError;
        int waited;
        boolean ifPresent;      // "@aim entity X if-present": no X is a pass (a repeated strike after the kill)
        AimOp(int no, String text, String how, String arg, String[] nums) { super(no, text); this.how = how; this.arg = arg; this.nums = nums; }

        @Override Res start(PlaytestRunner r, Minecraft mc) throws Exception {
            found = null; serverError = null; waited = 0;
            var p = mc.player;
            if (how.equals("look")) {
                setRot(p, (float) Double.parseDouble(nums[0]), (float) Double.parseDouble(nums[1]));
                r.aimed = null;
                return pass("looking yaw " + nums[0] + " pitch " + nums[1] + "; crosshair " + r.pickDesc(mc));
            }
            if (how.equals("pos")) {
                double[] v = new double[3];
                double[] base = {p.getX(), p.getY(), p.getZ()};
                for (int i = 0; i < 3; i++) {
                    String s = nums[i];
                    v[i] = s.startsWith("~") ? base[i] + (s.length() > 1 ? Double.parseDouble(s.substring(1)) : 0) : Double.parseDouble(s);
                }
                lookAt(p, new Vec3(v[0], v[1], v[2]));
                r.aimed = null;
                return pass(String.format(Locale.ROOT, "looking at %.1f %.1f %.1f; crosshair %s", v[0], v[1], v[2], r.pickDesc(mc)));
            }
            if (arg.startsWith("@") || UUID_RX.matcher(arg).matches()) {      // a selector, or one entity's UUID ({it})
                r.selectEntities(mc, arg, l -> found = l, e -> serverError = e);
                return null;
            }
            String want = arg.contains(":") ? arg : "minecraft:" + arg;
            Entity best = null;
            double bestSq = Double.MAX_VALUE;
            List<String> near = new ArrayList<>();
            for (Entity e : mc.level.getEntities(p, p.getBoundingBox().inflate(64.0), x -> true)) {
                String id = typeId(e);
                double d = e.distanceToSqr(p);
                if (d > 64.0 * 64.0) continue;
                if (near.size() < 6 && !near.contains(id)) near.add(id);
                if (id.equals(want) && d < bestSq) { best = e; bestSq = d; }
            }
            if (best == null && ifPresent) { r.aimed = null; return pass("no " + want + " within 64 blocks: nothing to aim at (if-present)"); }
            if (best == null) return fail("no " + want + " within 64 blocks (near: " + (near.isEmpty() ? "nothing" : String.join(", ", near)) + ")");
            return r.aimAt(mc, best);
        }

        @Override Res tick(PlaytestRunner r, Minecraft mc) {
            if (serverError != null) return fail("selector " + arg + ": " + serverError);
            List<double[]> f = found;
            if (f == null) return ++waited > 100 ? fail("selector " + arg + ": no answer from the server") : null;
            var p = mc.player;
            Entity best = null;
            double bestSq = Double.MAX_VALUE;
            for (double[] e : f) {
                Entity ce = mc.level.getEntity((int) e[0]);
                if (ce == null) continue;
                double d = ce.distanceToSqr(p);
                if (d <= 64.0 * 64.0 && d < bestSq) { best = ce; bestSq = d; }
            }
            if (best == null && ifPresent) { r.aimed = null; return pass("selector " + arg + ": nothing to aim at (if-present)"); }
            if (best == null) return fail("selector " + arg + " matched " + f.size() + " entit(ies), none within 64 blocks of the player");
            return r.aimAt(mc, best);
        }
    }

    static final class KeyOp extends Op {
        final String name;
        final int hold;
        KeyMapping km;
        InputConstants.Key raw;
        int t;
        boolean released;
        String how = "";
        KeyOp(int no, String text, String name, int hold) { super(no, text); this.name = name; this.hold = hold; }

        @Override Res start(PlaytestRunner r, Minecraft mc) {
            t = 0; released = false; how = "";
            km = null; raw = null;
            List<String> names = new ArrayList<>();
            for (KeyMapping k : mc.options.keyMappings) {
                names.add(k.getName());
                if (k.getName().equals(name)) km = k;
            }
            if (km == null && (name.startsWith("key.keyboard.") || name.startsWith("key.mouse."))) {
                // a raw key by its InputConstants name (key.keyboard.escape closes a screen): no mapping is bound to it
                raw = InputConstants.getKey(name);
                if (raw == null || raw.equals(InputConstants.UNKNOWN)) return fail("no key named " + name);
                how = Input.pressKey(mc, raw, true);
                return null;
            }
            if (km == null) return fail("no key mapping named " + name + " (a raw key is key.keyboard.<name>, e.g. "
                    + "key.keyboard.escape); nearest: " + nearest(name, names));
            if (km == mc.options.keyAttack && r.aimed != null) {
                r.pick(mc);
                HitResult hr = mc.hitResult;
                if (!(hr instanceof EntityHitResult ehr) || ehr.getEntity() != r.aimed) {
                    // The crosshair is not on the aimed entity (moved, too far, behind something): hit it directly the way
                    // a real attack does, and say so -- the observation records which path was taken.
                    String on = r.pickDesc(mc);
                    // The server drops an attack beyond the player's reach without a word (measured: two "hits" from 6
                    // blocks, the target untouched) -- so say it here, where the script can be fixed.
                    // by reflection: the reach methods are not named alike on every version (absent: no check)
                    Object inReach = R.call(mc.player, "canInteractWithEntity", r.aimed.getBoundingBox(), 1.0);
                    if (Boolean.FALSE.equals(inReach)) {
                        Object reach = R.call(mc.player, "entityInteractionRange");
                        return fail(name + ": " + typeId(r.aimed) + " is out of reach (" + String.format("%.1f", mc.player.distanceTo(r.aimed))
                                + " blocks" + (reach instanceof Double d ? String.format("; reach %.1f", d) : "")
                                + "): summon it or tp the player closer");
                    }
                    r.strike(mc, r.aimed);
                    how = "direct gameMode.attack on " + typeId(r.aimed) + " #" + r.aimed.getId() + " (crosshair " + on + ")";
                    r.note("aim", "attack: " + how);
                    released = true;
                    return pass(name + ": " + how);
                }
                how = "crosshair on " + typeId(r.aimed) + " #" + r.aimed.getId() + "; ";
                r.note("aim", "attack: crosshair hit " + typeId(r.aimed));
            }
            how += Input.press(mc, km, true);
            return null;
        }

        @Override Res tick(PlaytestRunner r, Minecraft mc) {
            if (released) return pass(name + ": " + how);
            if (++t >= hold) {
                if (raw != null) Input.pressKey(mc, raw, false); else Input.press(mc, km, false);
                released = true;
            }
            return null;
        }
    }

    /**
     * <b>@fight &lt;selector or UUID&gt; within &lt;duration&gt; [inside &lt;x0&gt; &lt;z0&gt; &lt;x1&gt; &lt;z1&gt;]</b> (block
     * columns, inclusive; {@code ~} is relative to where he stands when the fight begins): beat every entity it matches,
     * the way a player does, with whatever is in his hand (pick it first: @key key.hotbar.N). Nearest first, the target
     * re-chosen as they move; he walks up to reach and swings only at full attack charge, so the result does not depend
     * on how fast a script clicks. Walking that makes no headway for a second is answered with a jump and a step aside.
     * With {@code inside} he does not walk out of that box (an arena's floor): at its edge he holds his ground and lets
     * them come, and if a hit knocks him out of it he walks back in. While he is knocked out, he waits.
     *
     * <p>Who is left is the SERVER's answer (its living matches), never the client's view: a match the client has not
     * got yet is walked toward by where the server says it is. PASS when every one it matched is beaten; FAIL at the
     * time limit, naming each one left, where it is and how far, and FAIL when it matches nothing alive from the start.
     */
    static final class FightOp extends Op {
        static final int RESELECT = 10;         // ticks between asking the server who is left
        static final int STUCK_WINDOW = 20;     // ticks of walking that must close some distance
        static final double STUCK_GAIN = 0.5;   // blocks that window must close
        static final int UNSTICK = 12;          // ticks of jump + side step
        static final int MIN_SWING_GAP = 4;     // ticks between swings while the charge can be read
        static final int BLIND_SWING_GAP = 10;  // ticks between swings when it cannot (about a sword's full charge)
        static final String USAGE = "@fight <selector or UUID> within <duration> [inside <x0> <z0> <x1> <z1>]";
        final String selector;
        final int limit;
        final String[] boxArgs;                 // {x0, z0, x1, z1} as written, or null
        double[] box;                           // resolved at the start
        KeyMapping fwd, jump, left, right, side;
        int t, sinceSwing, swings, unsticks, unstickLeft, windowStart;
        double windowDist;
        boolean asked, stepLeft, blindCharge;
        volatile List<double[]> found;
        volatile String serverError;
        final Map<Integer, String> beaten = new LinkedHashMap<>();   // every one it matched alive: id -> type, once seen
        final Set<KeyMapping> held = Collections.newSetFromMap(new IdentityHashMap<>());

        FightOp(int no, String text, String selector, int limit, String[] boxArgs) {
            super(no, text); this.selector = selector; this.limit = limit; this.boxArgs = boxArgs;
        }

        static FightOp parse(int no, String text, String arg) throws ScriptError {
            Matcher m = Pattern.compile("(\\S+)\\s+within\\s+(\\S+)(?:\\s+inside\\s+(\\S+)\\s+(\\S+)\\s+(\\S+)\\s+(\\S+))?").matcher(arg.trim());
            if (!m.matches() || !(m.group(1).startsWith("@") || UUID_RX.matcher(m.group(1)).matches())) throw new ScriptError(no, USAGE);
            int limit = ticks(m.group(2), no);
            if (limit < 20) throw new ScriptError(no, "@fight: within at least 1s");
            String[] box = null;
            if (m.group(3) != null) {
                box = new String[]{m.group(3), m.group(4), m.group(5), m.group(6)};
                for (String c : box) coord(c, no);
            }
            return new FightOp(no, text, m.group(1), limit, box);
        }

        @Override Res start(PlaytestRunner r, Minecraft mc) {
            t = 0; sinceSwing = 1000; swings = 0; unsticks = 0; unstickLeft = 0; windowStart = 0; windowDist = -1;
            asked = false; blindCharge = false; found = null; serverError = null; beaten.clear(); held.clear(); side = null;
            fwd = mapping(mc, "key.forward"); jump = mapping(mc, "key.jump");
            left = mapping(mc, "key.left"); right = mapping(mc, "key.right");
            if (fwd == null || jump == null || left == null || right == null) return fail("no key.forward/jump/left/right mapping on this version");
            box = null;
            if (boxArgs != null) {
                var p = mc.player;
                double[] b = new double[4];
                for (int i = 0; i < 4; i++) {
                    String c = boxArgs[i];
                    double base = i % 2 == 0 ? p.getX() : p.getZ();
                    b[i] = Math.floor(c.startsWith("~") ? base + (c.length() > 1 ? Double.parseDouble(c.substring(1)) : 0) : Double.parseDouble(c));
                }
                if (b[0] > b[2] || b[1] > b[3]) return fail("@fight inside: x0 <= x1 and z0 <= z1 (here " + java.util.Arrays.toString(b) + ")");
                box = b;
            }
            return null;
        }

        @Override Res tick(PlaytestRunner r, Minecraft mc) {
            t++; sinceSwing++;
            if (serverError != null) return fail("selector " + selector + ": " + serverError);
            if (!asked || t % RESELECT == 0) {
                asked = true;
                r.selectEntities(mc, selector, l -> found = l, e -> serverError = e);
            }
            List<double[]> f = found;
            if (f == null) return t > 100 ? fail("selector " + selector + ": no answer from the server") : null;
            var p = mc.player;
            List<double[]> alive = new ArrayList<>();
            for (double[] e : f) {
                if (e[4] == 0) continue;            // dying: beaten
                alive.add(e);
                int id = (int) e[0];
                Entity ce = mc.level.getEntity(id);
                if (!beaten.containsKey(id) || beaten.get(id) == null) beaten.put(id, ce == null ? null : typeId(ce));
            }
            if (alive.isEmpty()) {
                // nothing to fight from the start is a FAIL: whatever should have made the mob did not
                return beaten.isEmpty() ? fail("selector " + selector + " matched nothing alive: nothing to fight")
                    : pass(String.format(Locale.ROOT, "beat %d (%s) in %.1f s: %d swing(s), %d unstick(s)%s", beaten.size(),
                        kinds(), t / 20.0, swings, unsticks, blindCharge ? "; the attack charge could not be read on this version, "
                        + "so a swing every " + BLIND_SWING_GAP + " ticks" : ""));
            }
            if (t > limit) return fail(String.format(Locale.ROOT, "within %.0f s: %d of %d left: %s", limit / 20.0,
                alive.size(), beaten.size(), leftList(mc, alive)) + (Boolean.TRUE.equals(R.call(p, "isCreative"))
                    ? " (he is in creative mode: mobs do not come for him; `gamemode survival` first)" : ""));
            if (!p.isAlive()) { stopMoving(mc); return null; }          // knocked out: no steering through the death screen

            double[] nearest = alive.get(0);
            for (double[] e : alive) if (dist2(p, e) < dist2(p, nearest)) nearest = e;
            Entity target = mc.level.getEntity((int) nearest[0]);   // null: the client has not got it yet
            double tx = target != null ? target.getX() : nearest[1], tz = target != null ? target.getZ() : nearest[3];
            if (target != null) r.aimAt(mc, target); else lookAt(p, new Vec3(tx, nearest[2] + 1.6, tz));

            if (box != null && !inBox(p.getX(), p.getZ(), 0.3)) {      // knocked out of the box: back to its middle first
                stopUnstick(mc);
                lookAt(p, new Vec3((box[0] + box[2]) / 2 + 0.5, p.getEyePosition().y(), (box[1] + box[3]) / 2 + 0.5));
                hold(mc, fwd, true);
                return null;
            }
            double dist = target != null ? Math.sqrt(target.distanceToSqr(p)) : Math.sqrt(dist2(p, nearest));
            if (target == null || dist > reach(p) - 0.5) {             // walk up to it
                double[] dir = unit(tx - p.getX(), tz - p.getZ());
                if (box != null && !inBox(p.getX() + dir[0] * 0.8, p.getZ() + dir[1] * 0.8, 0.3)) {
                    stopMoving(mc);                                   // at the box's edge: hold, let it come
                    return null;
                }
                hold(mc, fwd, true);
                if (unstickLeft > 0) {
                    unstickLeft--;
                    hold(mc, jump, unstickLeft > UNSTICK / 2);
                    if (side != null) hold(mc, side, true);
                    if (unstickLeft == 0) { stopUnstick(mc); windowDist = -1; }
                    return null;
                }
                if (windowDist < 0) { windowDist = dist; windowStart = t; }
                else if (t - windowStart >= STUCK_WINDOW) {
                    if (windowDist - dist < STUCK_GAIN) {               // no headway: jump and step aside, on the box's side
                        unsticks++; unstickLeft = UNSTICK; stepLeft = !stepLeft; side = sideStep(p, dir);
                        r.note("fight", String.format(Locale.ROOT, "no headway at %.1f blocks: jump and step aside", dist));
                    }
                    windowDist = dist; windowStart = t;
                }
                return null;
            }
            stopMoving(mc);                                             // in reach: stand and swing at full charge
            if (charged(p) && sinceSwing >= (blindCharge ? BLIND_SWING_GAP : MIN_SWING_GAP)) {
                r.pick(mc);
                if (!(mc.hitResult instanceof EntityHitResult ehr) || ehr.getEntity() != target) {
                    r.note("fight", "swing at " + typeId(target) + " #" + target.getId() + " off the crosshair");
                }
                r.strike(mc, target);
                swings++; sinceSwing = 0;
            }
            return null;
        }

        @Override void stop(PlaytestRunner r, Minecraft mc) {
            for (KeyMapping k : new ArrayList<>(held)) Input.press(mc, k, false);
            held.clear();
        }

        /** The side to step to (his left or right of {@code dir}, alternating), or null when neither stays in the box. */
        KeyMapping sideStep(Entity p, double[] dir) {
            double[] l = {dir[1], -dir[0]};                         // his left, facing dir
            KeyMapping first = stepLeft ? left : right, second = stepLeft ? right : left;
            for (KeyMapping k : new KeyMapping[]{first, second}) {
                double sx = k == left ? l[0] : -l[0], sz = k == left ? l[1] : -l[1];
                if (box == null || inBox(p.getX() + sx * 1.5, p.getZ() + sz * 1.5, 0.3)) return k;
            }
            return null;
        }

        boolean inBox(double x, double z, double margin) {
            return x >= box[0] + margin && x <= box[2] + 1 - margin && z >= box[1] + margin && z <= box[3] + 1 - margin;
        }

        static double dist2(Entity p, double[] e) {
            double dx = e[1] - p.getX(), dy = e[2] - p.getY(), dz = e[3] - p.getZ();
            return dx * dx + dy * dy + dz * dz;
        }

        static double[] unit(double dx, double dz) {
            double d = Math.sqrt(dx * dx + dz * dz);
            return d < 1e-6 ? new double[]{0, 0} : new double[]{dx / d, dz / d};
        }

        /** Is the attack fully charged? The game's own scale where it can be read; else the blind gap alone (and said). */
        boolean charged(Entity p) {
            Object v = R.call(p, "getAttackStrengthScale", 0.5F);
            if (v instanceof Float f) return f >= 0.95F;
            blindCharge = true;
            return true;
        }

        void hold(Minecraft mc, KeyMapping k, boolean down) {
            if (down == held.contains(k)) return;
            Input.press(mc, k, down);
            if (down) held.add(k); else held.remove(k);
        }

        void stopUnstick(Minecraft mc) {
            unstickLeft = 0;
            hold(mc, jump, false);
            if (side != null) hold(mc, side, false);
            side = null;
        }

        void stopMoving(Minecraft mc) {
            stopUnstick(mc);
            hold(mc, fwd, false);
            windowDist = -1;
        }

        String kinds() {
            Map<String, Integer> n = new LinkedHashMap<>();
            for (String k : beaten.values()) n.merge(k == null ? "an entity out of view" : k, 1, Integer::sum);
            List<String> out = new ArrayList<>();
            n.forEach((k, c) -> out.add(c + "× " + k));
            return String.join(", ", out);
        }

        String leftList(Minecraft mc, List<double[]> alive) {
            List<String> out = new ArrayList<>();
            for (double[] e : alive) {
                Entity ce = mc.level.getEntity((int) e[0]);
                out.add(String.format(Locale.ROOT, "%s #%d at %.0f %.0f %.0f, %.1f blocks%s%s", ce == null ? "an entity" : typeId(ce),
                    (int) e[0], e[1], e[2], e[3], Math.sqrt(dist2(mc.player, e)), ce == null ? " (not in his view)" : "",
                    box != null && !inBox(e[1], e[3], 0) ? ", outside the box" : ""));
            }
            return String.join("; ", out);
        }
    }

    static final class ClickOp extends Op {
        final int slot;
        final String button;
        final String how;   // left | right | shift (a slot or an item click)
        ClickOp(int no, String text, int slot, String button, String how) {
            super(no, text); this.slot = slot; this.button = button; this.how = how;
        }

        /** The click type (PICKUP, or QUICK_MOVE for shift) and mouse button (1 for right) of this slot click. */
        Object[] kind(Class<?> ct) {
            Object type = ct.isEnum() ? enumValue(ct, how.equals("shift") ? "QUICK_MOVE" : "PICKUP") : null;
            return new Object[] {type, how.equals("right") ? 1 : 0};
        }

        @Override Res start(PlaytestRunner r, Minecraft mc) throws Exception {
            Screen screen = mc.screen;
            if (screen == null) return fail("no screen is open");
            if (slot == -2) {
                // @click item "<name>" | /regex/: the open menu's first slot whose item's name contains the text or matches
                // the regex (the container's own slots first, the player's inventory after), so a page whose size moves
                // its tiles needs no slot math, and a script can take whichever of several choices the page offers.
                var menu = mc.player.containerMenu;
                int found = -1;
                List<String> names = new ArrayList<>();
                for (int i = 0; i < menu.slots.size(); i++) {
                    var st = menu.slots.get(i).getItem();
                    if (st.isEmpty()) continue;
                    String nm = st.getHoverName().getString();
                    if (names.size() < 60) names.add("\"" + nm + "\"");
                    if (found < 0 && matches(button, List.of(nm))) found = i;
                }
                if (found < 0) return fail("no slot whose item name matches \"" + button + "\" in " + screen.getClass().getSimpleName() + " (items: " + names + ")");
                Method m = R.method(mc.gameMode.getClass(), "handleInventoryMouseClick", 5);
                if (m == null) m = R.method(mc.gameMode.getClass(), "handleContainerInput", 5);
                if (m == null) return fail("no MultiPlayerGameMode slot-click method on this version");
                Object[] k = kind(m.getParameterTypes()[3]);
                String nm = menu.slots.get(found).getItem().getHoverName().getString();
                m.invoke(mc.gameMode, menu.containerId, found, k[1], k[0], mc.player);
                return pass(how + "-clicked slot " + found + " (\"" + nm + "\") of " + screen.getClass().getSimpleName() + "; carried "
                    + menu.getCarried().getHoverName().getString() + " x" + menu.getCarried().getCount());
            }
            if (button == null) {
                var menu = mc.player.containerMenu;
                if (slot < 0 || slot >= menu.slots.size()) return fail("slot " + slot + " out of range: the open menu has " + menu.slots.size() + " slots");
                Method m = R.method(mc.gameMode.getClass(), "handleInventoryMouseClick", 5);
                if (m == null) m = R.method(mc.gameMode.getClass(), "handleContainerInput", 5);
                if (m == null) return fail("no MultiPlayerGameMode slot-click method on this version");
                Object[] k = kind(m.getParameterTypes()[3]);
                m.invoke(mc.gameMode, menu.containerId, slot, k[1], k[0], mc.player);
                return pass(how + "-clicked slot " + slot + " of " + screen.getClass().getSimpleName() + "; carried "
                    + menu.getCarried().getHoverName().getString() + " x" + menu.getCarried().getCount());
            }
            List<String> seen = new ArrayList<>();
            AbstractWidget hit = null;
            // a dialog (1.21.6+ server dialogs, the wish screen) puts its buttons inside a layout container: walk
            // nested children too (bounded), top-level first
            java.util.ArrayDeque<GuiEventListener> todo = new java.util.ArrayDeque<>(screen.children());
            for (int guard = 0; !todo.isEmpty() && guard < 500; guard++) {
                GuiEventListener l = todo.poll();
                if (l instanceof net.minecraft.client.gui.components.events.ContainerEventHandler c && !(l instanceof Screen)) todo.addAll(c.children());
                if (!(l instanceof AbstractWidget w)) continue;
                String msg = w.getMessage().getString();
                if (seen.size() < 60) seen.add("\"" + msg + "\"");
                if (hit == null && w.visible && w.active && matches(button, List.of(msg))) hit = w;
            }
            if (hit == null) return fail("no active widget whose message matches \"" + button + "\" on " + screen.getClass().getSimpleName() + " (widgets: " + seen + ")");
            double x = hit.getX() + hit.getWidth() / 2.0, y = hit.getY() + hit.getHeight() / 2.0;
            String how = Input.clickScreen(screen, x, y);
            return pass("clicked \"" + hit.getMessage().getString() + "\" at " + (int) x + "," + (int) y + " (" + how + ")");
        }

        @Override Res tick(PlaytestRunner r, Minecraft mc) { return pass(""); }
    }

    /** @type "<text>": the open screen's text box is set to the text (what was there is replaced), as if typed: the focused box, else the first one on
     *  the screen (an EditBox or a MultiLineEditBox: any widget with getValue()/setValue(String)), which is then
     *  focused. Its responders run as they do for typing. Reflection keeps it the same on every version. */
    static final class TypeOp extends Op {
        final String typed;
        TypeOp(int no, String text, String typed) { super(no, text); this.typed = typed; }

        static boolean isBox(Object o) {
            if (!(o instanceof AbstractWidget)) return false;
            // a text box's value is a String; a CycleButton also has getValue/setValue, of its option type
            Method set = R.method(o.getClass(), "setValue", 1);
            return set != null && set.getParameterTypes()[0] == String.class && R.method(o.getClass(), "getValue", 0) != null;
        }

        @Override Res start(PlaytestRunner r, Minecraft mc) throws Exception {
            Screen screen = mc.screen;
            if (screen == null) return fail("no screen is open");
            Object box = isBox(screen.getFocused()) ? screen.getFocused() : null;
            List<String> seen = new ArrayList<>();
            // a dialog puts its box inside a layout container: walk nested children (bounded) to find it
            java.util.ArrayDeque<GuiEventListener> todo = new java.util.ArrayDeque<>(screen.children());
            for (int guard = 0; box == null && !todo.isEmpty() && guard < 500; guard++) {
                GuiEventListener l = todo.poll();
                seen.add(l.getClass().getSimpleName());
                if (isBox(l) && ((AbstractWidget) l).visible && ((AbstractWidget) l).active) box = l;
                else if (l instanceof net.minecraft.client.gui.components.events.ContainerEventHandler c) todo.addAll(c.children());
            }
            if (box == null) return fail("no text box on " + screen.getClass().getSimpleName() + " (widgets: " + seen + ")");
            if (screen.children().contains(box)) screen.setFocused((GuiEventListener) box);
            else ((AbstractWidget) box).setFocused(true);
            Method get = R.method(box.getClass(), "getValue", 0), set = R.method(box.getClass(), "setValue", 1);
            // the box ends up holding exactly the text, as select-all then typing would leave it: a box a mod pre-fills
            // (an idea, a last search) must not turn "a hedgehog" into "<the idea>a hedgehog"
            set.invoke(box, typed);
            String after = String.valueOf(get.invoke(box));
            if (!after.equals(typed)) return fail("typed into " + box.getClass().getSimpleName() + " but it holds \"" + after + "\" (a length limit?)");
            return pass("typed \"" + typed + "\" into " + box.getClass().getSimpleName() + " on " + screen.getClass().getSimpleName());
        }

        @Override Res tick(PlaytestRunner r, Minecraft mc) { return pass(""); }
    }

    /**
     * <b>@mine pos &lt;x&gt; &lt;y&gt; &lt;z&gt; within &lt;duration&gt;</b> ({@code ~} relative to where he stands): break one
     * block the way a player does. Every tick he looks at the block's centre and the attack key stays held, so the game's
     * own mining does the work: its speed for what is in his hand, its cracks and sounds, the server's checks. No fixed
     * hold: an aim that settles late or a slow tick only takes longer. PASS when the SERVER says the block is air; FAIL at
     * the time limit (counted from the first swing) naming the block, where the crosshair is, what is in his hand and his
     * game mode; FAIL at once when the block is already air (nothing to mine: the coordinates are wrong) or out of reach.
     * The game mines only while it counts the mouse as grabbed (its window focused); where it does not, the grab flag is
     * set for this line, said in the result, and put back after.
     */
    static final class MineOp extends Op {
        static final String USAGE = "@mine pos <x> <y> <z> within <duration>";
        static final int POLL = 5;              // ticks between asking the server whether the block is gone
        final String[] c;
        final int limit;
        net.minecraft.core.BlockPos pos;
        Vec3 centre;
        KeyMapping km;
        Object mouse;
        int t;
        boolean pressed, grabSet, asked;
        String block = "", how = "", grabNote = "";
        volatile String server;                 // the server's answer: "" air, "?<why>" no answer, else the block's id

        MineOp(int no, String text, String[] c, int limit) { super(no, text); this.c = c; this.limit = limit; }

        static MineOp parse(int no, String text, String arg) throws ScriptError {
            Matcher m = Pattern.compile("pos\\s+(\\S+)\\s+(\\S+)\\s+(\\S+)\\s+within\\s+(\\S+)").matcher(arg.trim());
            if (!m.matches()) throw new ScriptError(no, USAGE);
            String[] c = {m.group(1), m.group(2), m.group(3)};
            for (String x : c) coord(x, no);
            int limit = ticks(m.group(4), no);
            if (limit < 1) throw new ScriptError(no, "@mine: within at least 1t");
            return new MineOp(no, text, c, limit);
        }

        String at() { return pos.getX() + " " + pos.getY() + " " + pos.getZ(); }

        @Override Res start(PlaytestRunner r, Minecraft mc) {
            t = 0; pressed = false; grabSet = false; asked = true; block = ""; how = ""; grabNote = ""; server = null;
            var p = mc.player;
            double[] base = {p.getX(), p.getY(), p.getZ()};
            int[] b = new int[3];
            for (int i = 0; i < 3; i++) {
                String s = c[i];
                b[i] = (int) Math.floor(s.startsWith("~") ? base[i] + (s.length() > 1 ? Double.parseDouble(s.substring(1)) : 0) : Double.parseDouble(s));
            }
            pos = new net.minecraft.core.BlockPos(b[0], b[1], b[2]);
            centre = new Vec3(b[0] + 0.5, b[1] + 0.5, b[2] + 0.5);
            km = mc.options.keyAttack;
            mouse = R.get(mc, "mouseHandler");
            double d = p.getEyePosition().distanceTo(centre);
            Object reach = R.call(p, "blockInteractionRange");     // by reflection: absent, no check
            if (reach instanceof Double rr && d > rr + 0.87) {     // 0.87: the centre is up to half a diagonal from a face
                return fail(String.format(Locale.ROOT, "the block at %s is out of reach (%.1f blocks from his eyes; reach %.1f): "
                    + "tp him closer first", at(), d, rr));
            }
            r.serverBlock(mc, pos, x -> server = x);
            return null;
        }

        @Override Res tick(PlaytestRunner r, Minecraft mc) {
            t++;
            String s = server;
            if (block.isEmpty()) {              // the first answer: what is there to mine
                if (s == null) return t > COMMAND_TIMEOUT_TICKS ? fail("no answer from the server about the block at " + at()) : null;
                if (s.startsWith("?")) return fail("the block at " + at() + ": " + s.substring(1));
                if (s.isEmpty()) return fail("the block at " + at() + " is already air: nothing to mine (wrong coordinates? "
                    + "~ is where he stands)");
                block = s; server = null; asked = false; t = 0;
            } else if (s != null) {
                if (s.isEmpty()) {
                    return pass(block + " at " + at() + " broken after " + ticksText(t) + " (attack: " + how + ")"
                        + (grabSet ? "; the game window was not focused: the mouse-grab flag was set for this line" : ""));
                }
                server = null; asked = false;
            }
            var p = mc.player;
            if (mc.level.getBlockState(pos).isAir()) {
                // gone on his side: let go at once, so the held key does not start on the block behind it, and ask the
                // server (which can still put it back: then he takes hold again)
                release(mc);
                if (!asked) { asked = true; r.serverBlock(mc, pos, x -> server = x); }
            } else {
                lookAt(p, centre);
                r.pick(mc);
                if (!pressed) { how = Input.press(mc, km, true); pressed = true; }
                if (!km.isDown()) km.setDown(true);      // the first press of an unfocused window can grab instead
                Object grabbed = mouse == null ? null : R.call(mouse, "isMouseGrabbed");
                if (grabbed == null) {
                    grabNote = "; could not ask whether the mouse is grabbed (no MouseHandler.isMouseGrabbed on this version): "
                        + "an unfocused window may never mine";
                } else if (Boolean.FALSE.equals(grabbed) && mc.screen == null) {
                    Field f = R.field(mouse.getClass(), "mouseGrabbed");
                    try {
                        if (f == null) throw new NoSuchFieldException("mouseGrabbed");
                        f.setBoolean(mouse, true); grabSet = true; grabNote = "";
                    } catch (Exception e) {
                        grabNote = "; the game window is not focused and the mouse-grab flag could not be set (" + e + "): "
                            + "the held attack key does not mine until it is";
                    }
                }
                if (!asked && t % POLL == 0) { asked = true; r.serverBlock(mc, pos, x -> server = x); }
            }
            if (t >= limit) {
                return fail(block + " at " + at() + " is still there after " + ticksText(limit) + "; crosshair " + crosshair(r, mc)
                    + "; in hand " + p.getMainHandItem().getHoverName().getString() + "; mode "
                    + String.valueOf(R.call(mc.gameMode, "getPlayerMode")).toLowerCase(Locale.ROOT)
                    + (mc.screen != null ? "; a screen is open (" + mc.screen.getClass().getSimpleName() + "): mining needs none" : "")
                    + grabNote);
            }
            return null;
        }

        String crosshair(PlaytestRunner r, Minecraft mc) {
            r.pick(mc);
            if (mc.hitResult instanceof net.minecraft.world.phys.BlockHitResult bh && bh.getType() == HitResult.Type.BLOCK) {
                var q = bh.getBlockPos();
                return "on the block at " + q.getX() + " " + q.getY() + " " + q.getZ() + (q.equals(pos) ? " (this one)" : " (another, in the way)");
            }
            return r.pickDesc(mc);
        }

        void release(Minecraft mc) {
            if (pressed) { Input.press(mc, km, false); km.setDown(false); pressed = false; }
        }

        @Override void stop(PlaytestRunner r, Minecraft mc) {
            release(mc);
            if (grabSet) {
                Field f = R.field(mouse.getClass(), "mouseGrabbed");
                try { if (f != null) f.setBoolean(mouse, false); } catch (Exception ignored) { }
                grabSet = false;
            }
        }
    }

    /** @repeat N [until C] ... @end-repeat, and @repeat each <selector> max N [until C] ... @end-repeat.
     *  The block runs up to N times (each: up to N times for every entity the selector matched when the block began,
     *  `{it}` in its lines standing for that entity's UUID), stopping as soon as the command C succeeds (C may use
     *  {it} too). A block line that fails fails the step; an `until` never met after N runs fails it, naming N. */
    static final class RepeatOp extends Op {
        static final String DUMMY = "00000000-0000-0000-0000-000000000000";
        final int max;
        final String until, each;
        final List<String[]> body;
        List<String> targets;
        int ti, iter, oi, phase, waited, runs;
        List<Op> ops;
        Op cur;
        volatile CmdResult res;
        volatile List<String> found;
        volatile String serverError;
        RepeatOp(int no, String text, int max, String until, String each, List<String[]> body) {
            super(no, text); this.max = max; this.until = until; this.each = each; this.body = body;
        }

        static RepeatOp parse(int no, String text, String arg, List<String[]> body) throws ScriptError {
            // every block is bounded by an explicit N: a condition that never comes true ends in a FAIL naming N, never in
            // a loop that only the run's timeout stops
            String usage = "@repeat <N> [until <command>] | @repeat each <selector> max <N> [until <command>]";
            String rest = arg.trim(), each = null, until = null;
            int max = 1;
            int u = (" " + rest).indexOf(" until ");
            if (u >= 0) {
                until = rest.substring(u + 5).trim();
                rest = rest.substring(0, Math.max(0, u - 1)).trim();
                if (until.isEmpty()) throw new ScriptError(no, usage);
            }
            String[] t = rest.isEmpty() ? new String[0] : rest.split("\\s+");
            try {
                if (t.length >= 2 && t[0].equals("each")) {
                    each = t[1];
                    if (t.length == 4 && t[2].equals("max")) max = Integer.parseInt(t[3]);
                    else throw new ScriptError(no, "@repeat each <selector> needs max <N> (the most runs per entity): " + usage);
                } else if (t.length == 1) {
                    max = Integer.parseInt(t[0]);
                } else throw new ScriptError(no, usage);
            } catch (NumberFormatException e) {
                throw new ScriptError(no, usage);
            }
            if (max < 1 || max > 1000) throw new ScriptError(no, "@repeat: N is 1-1000");
            if (each == null && until == null && max < 2) throw new ScriptError(no, "@repeat " + max + " does nothing a block would not");
            return new RepeatOp(no, text, max, until, each, body);
        }

        PlaytestRunner rref;
        Minecraft mref;
        int gone;
        volatile Boolean alive;

        @Override Res start(PlaytestRunner r, Minecraft mc) {
            rref = r; mref = mc;
            ti = 0; iter = 0; runs = 0; gone = 0; waited = 0; cur = null; res = null; found = null; serverError = null;
            if (each != null) {
                phase = 0;
                r.selectUuids(mc, each, l -> found = l, e -> serverError = e);
                return null;
            }
            targets = new ArrayList<>(); targets.add(null);
            return begin();
        }

        private Res begin() {
            iter = 0;
            return iterate();
        }

        /** Before each run for an entity: is it still ALIVE? A dying entity stays in the world for its death animation
         *  and a UUID selector still finds it (measured: `execute if entity <uuid>` true, then gone by the @aim), so the
         *  server is asked directly. A target that is gone or dying has nothing left to do: its loop is done, the next
         *  entity's begins. */
        private Res iterate() {
            if (targets.get(ti) != null) {
                phase = 3; waited = 0; alive = null;
                rref.entityAlive(mref, targets.get(ti), b -> alive = b);
                return null;
            }
            return build();
        }

        private Res build() {
            String it = targets.get(ti);
            ops = new ArrayList<>();
            try {
                for (String[] b : body) ops.add(bodyOp(Integer.parseInt(b[0]), it == null ? b[1] : b[1].replace("{it}", it)));
            } catch (ScriptError e) {
                return fail("block line: " + e.getMessage());
            }
            oi = 0; cur = null; phase = 1; runs++;
            return null;
        }

        private Res next(PlaytestRunner r, Minecraft mc) {
            ti++;
            if (ti >= targets.size()) {
                return pass((each == null ? "" : targets.size() + " entit(ies), ") + runs + " run(s) of the block"
                    + (until == null ? "" : ", until met") + (gone == 0 ? "" : "; " + gone + " dead or gone before a run (done)"));
            }
            return begin();
        }

        @Override Res tick(PlaytestRunner r, Minecraft mc) throws Exception {
            rref = r; mref = mc;
            if (phase == 3) {                      // the target's life before a run
                Boolean a = alive;
                if (a == null) return ++waited > COMMAND_TIMEOUT_TICKS ? fail("is " + targets.get(ti) + " alive: no answer from the server") : null;
                if (!a) {
                    gone++;
                    return next(r, mc);
                }
                return build();
            }
            if (phase == 0) {
                if (serverError != null) return fail("selector " + each + ": " + serverError);
                List<String> f = found;
                if (f == null) return ++waited > 100 ? fail("selector " + each + ": no answer from the server") : null;
                if (f.isEmpty()) return pass("selector " + each + " matched nothing: the block did not run");
                targets = f;
                return begin();
            }
            if (phase == 2) {                      // the until command's answer
                CmdResult x = res;
                if (x == null) return ++waited > COMMAND_TIMEOUT_TICKS ? fail("until " + until + ": no result from the server") : null;
                if (Boolean.TRUE.equals(x.success)) return next(r, mc);
                if (iter >= max) {
                    String who = targets.get(ti) == null ? "" : " for " + targets.get(ti);
                    return fail("until " + sub(until) + " not met after " + max + " run(s)" + who + (x.said().isEmpty() ? "" : ": " + x.said()));
                }
                return iterate();
            }
            for (int guard = 0; guard < 16; guard++) {   // phase 1: the block's lines, like a step's
                if (cur == null) {
                    if (oi >= ops.size()) {
                        iter++;
                        if (until != null) {
                            phase = 2; waited = 0; res = null;
                            r.runCommand(mc, sub(until), y -> res = y);
                            return null;
                        }
                        if (iter < max) return iterate();
                        return next(r, mc);
                    }
                    cur = ops.get(oi);
                    Res s0 = cur.start(r, mc);
                    if (s0 == null) return null;
                    Res d = done(r, s0);
                    if (d != null) return d;
                    continue;
                }
                Res s1 = cur.tick(r, mc);
                if (s1 == null) return null;
                Res d = done(r, s1);
                if (d != null) return d;
            }
            return null;
        }

        @Override void stop(PlaytestRunner r, Minecraft mc) {
            if (cur != null) cur.stop(r, mc);
        }

        private String sub(String c) {
            String it = targets == null || ti >= targets.size() ? null : targets.get(ti);
            return it == null ? c : c.replace("{it}", it);
        }

        /** A block line finished: null to go on, or the block's failure. */
        private Res done(PlaytestRunner r, Res x) {
            String who = targets.get(ti) == null ? "" : ", " + targets.get(ti);
            cur.stop(r, mref);
            r.say(TAG + ":     [" + cur.no + "] (run " + (iter + 1) + who + ") " + (x.ok ? "ok" : "FAIL") + (x.detail.isEmpty() ? "" : " -- " + x.detail));
            if (!x.ok) return fail("run " + (iter + 1) + who + ", line " + cur.no + ": " + cur.text + " -- " + x.detail);
            cur = null; oi++;
            return null;
        }
    }

    static final class ShotOp extends Op {
        final String name;
        Shot shot;
        int waited;
        ShotOp(int no, String text, String name) { super(no, text); this.name = name; }
        @Override Res start(PlaytestRunner r, Minecraft mc) { waited = 0; shot = r.takeShot(mc, name); return null; }
        @Override Res tick(PlaytestRunner r, Minecraft mc) {
            if (shot.done) return shot.error == null ? pass("saved " + shot.path) : fail("screenshot " + shot.file + ": " + shot.error);
            return ++waited > 200 ? fail("screenshot " + shot.file + " was not written within 10s") : null;
        }
    }

    static final class ExpectOp extends Op {
        final String kind, match;
        final boolean gone, explicitWithin;
        final int within;
        int t, sinceTick;
        ExpectOp(int no, String text, String kind, String match, boolean gone, int within, boolean explicitWithin) {
            super(no, text);
            this.kind = kind; this.match = match; this.gone = gone; this.within = within; this.explicitWithin = explicitWithin;
        }

        static ExpectOp parse(int no, String text, String arg) throws ScriptError {
            List<String> tok = new ArrayList<>(List.of(arg.trim().split("\\s+")));
            if (tok.isEmpty() || tok.get(0).isEmpty()) throw new ScriptError(no, "@expect <kind> <match> [gone] [within <duration>]");
            String kind = tok.remove(0).toLowerCase(Locale.ROOT);
            if (!KINDS.contains(kind)) throw new ScriptError(no, "unknown @expect kind '" + kind + "' (kinds: " + String.join(" ", new java.util.TreeSet<>(KINDS)) + ", and command)");
            int within = DEFAULT_EXPECT_TICKS;
            boolean explicit = false;
            if (tok.size() >= 2 && tok.get(tok.size() - 2).equals("within")) {
                within = ticks(tok.remove(tok.size() - 1), no);
                tok.remove(tok.size() - 1);
                explicit = true;
            }
            boolean gone = false;
            if (!tok.isEmpty() && tok.get(tok.size() - 1).equals("gone")) { gone = true; tok.remove(tok.size() - 1); }
            String match = unquote(String.join(" ", tok));
            if (match.isEmpty() && !kind.equals("error")) throw new ScriptError(no, "@expect " + kind + " needs a match");
            if (match.length() >= 2 && match.startsWith("/") && match.endsWith("/")) {
                try { Pattern.compile(match.substring(1, match.length() - 1)); } catch (Exception e) {
                    throw new ScriptError(no, "@expect: bad /regex/: " + e.getMessage());
                }
            }
            return new ExpectOp(no, text, kind, match, gone, within, explicit);
        }

        @Override Res start(PlaytestRunner r, Minecraft mc) {
            t = 0;
            sinceTick = r.tick;
            return null;
        }

        @Override Res tick(PlaytestRunner r, Minecraft mc) {
            Observer o = r.observers.get(kind);
            String unsupported = o.unsupported(r, mc);
            if (unsupported != null) return fail(kind + " cannot be observed on this version: " + unsupported);
            boolean event = o.isEvent();
            int window = event && gone && !explicitWithin ? 0 : within;
            String what = kind + " " + (match.isEmpty() ? "(any)" : "'" + match + "'");
            if (!gone) {
                String hit = o.holds(r, mc, match, sinceTick);
                if (hit != null) return pass(what + " seen: " + hit);
                if (t++ >= window) return fail(what + " not seen within " + ticksText(window) + "; observed: " + o.recentText());
                return null;
            }
            String hit = event ? o.holds(r, mc, match, r.stepStartTick) : o.present(r, mc, match);
            if (event) {
                if (hit != null) return fail(what + " was seen (expected none): " + hit);
                return t++ >= window ? pass(what + ": none" + (window > 0 ? " for " + ticksText(window) : "")) : null;
            }
            if (hit == null) return pass(what + " gone");
            if (t++ >= window) return fail(what + " still present after " + ticksText(window) + ": " + hit);
            return null;
        }
    }

    /**
     * <b>@expect command &lt;command&gt; [within &lt;duration&gt;]</b>: wait until a command succeeds. The command is sent
     * again as soon as the server has answered the last try (about once a tick), and the line passes at the first
     * success; at the time limit it FAILs naming the command and what its last try said. The one-line form of
     * {@code @repeat N until <command>}: where a script would wait a fixed time for the world to catch up and then
     * {@code @assert}, this waits exactly as long as the world needs, and no longer.
     */
    static final class ExpectCommandOp extends Op {
        static final String USAGE = "@expect command <command> [within <duration>]";
        final String cmd;
        final int within;
        volatile CmdResult res;
        int t, tries;
        String last = "";
        ExpectCommandOp(int no, String text, String cmd, int within) { super(no, text); this.cmd = cmd; this.within = within; }

        /** arg is what follows "@expect command". */
        static ExpectCommandOp parse(int no, String text, String arg) throws ScriptError {
            List<String> tok = new ArrayList<>(List.of(arg.trim().split("\\s+")));
            int within = DEFAULT_EXPECT_TICKS;
            if (tok.size() >= 2 && tok.get(tok.size() - 2).equals("within")) {
                within = ticks(tok.remove(tok.size() - 1), no);
                tok.remove(tok.size() - 1);
            }
            String c = String.join(" ", tok).trim();
            if (c.startsWith("/")) c = c.substring(1);
            if (c.isEmpty()) throw new ScriptError(no, USAGE);
            return new ExpectCommandOp(no, text, c, within);
        }

        @Override Res start(PlaytestRunner r, Minecraft mc) {
            t = 0; tries = 1; last = ""; res = null;
            r.runCommand(mc, cmd, x -> res = x);
            return null;
        }

        @Override Res tick(PlaytestRunner r, Minecraft mc) {
            t++;
            CmdResult x = res;
            if (x != null) {
                if (Boolean.TRUE.equals(x.success)) {
                    return pass("/" + cmd + " succeeded after " + ticksText(t) + " (" + tries + " tr" + (tries == 1 ? "y" : "ies") + ")"
                        + (x.said().isEmpty() ? "" : ": " + x.said()));
                }
                last = x.success == null ? (x.said().isEmpty() ? "no result" : x.said()) : (x.said().isEmpty() ? "failed" : x.said());
            }
            if (t >= within) {
                return fail("/" + cmd + " did not succeed within " + ticksText(within) + " (" + tries + " tr"
                    + (tries == 1 ? "y" : "ies") + "; last: " + (x == null && last.isEmpty() ? "no answer from the server" : last) + ")");
            }
            if (x != null) {                       // answered and not yet true: ask again
                res = null; tries++;
                r.runCommand(mc, cmd, y -> res = y);
            }
            return null;
        }
    }

    static String ticksText(int t) {
        return t % 20 == 0 ? (t / 20) + "s" : t + "t";
    }

    // ═══════════════════════════════════════════════════════════════════════════════════ observers
    /**
     * One kind of observation. Adding a kind = one subclass here + its name in {@link #KINDS} (and in tools/playtest-lint.py):
     * poll() runs every tick and records what appeared; holds() answers an @expect; present() answers @expect ... gone.
     */
    abstract static class Observer {
        final String name;
        final Deque<String> recent = new ArrayDeque<>();
        Observer(String name) { this.name = name; }
        /** Is this a stream of events (chat, error) rather than a state that comes and goes? */
        boolean isEvent() { return false; }
        /** null when this version lets us observe the kind; else what is missing. */
        String unsupported(PlaytestRunner r, Minecraft mc) { return null; }
        abstract void poll(PlaytestRunner r, Minecraft mc);
        /** The matching observation as text, or null. */
        abstract String holds(PlaytestRunner r, Minecraft mc, String match, int sinceTick);
        String present(PlaytestRunner r, Minecraft mc, String match) { return holds(r, mc, match, Integer.MIN_VALUE); }
        String recentText() {
            synchronized (recent) { return recent.isEmpty() ? "nothing" : String.join(" ; ", recent); }
        }
    }

    final Map<String, Observer> observers = new LinkedHashMap<>();

    private void registerObservers() {
        add(new ScreenObs());
        add(new ChatObs());
        add(new TitleObs());
        add(new ActionbarObs());
        add(new BossbarObs());
        add(new SubtitleObs());
        add(new SoundObs());
        add(new ErrorObs());
    }

    private void add(Observer o) { observers.put(o.name, o); }

    /** Record an observation of a kind: the kind's recent list (for FAIL details) and the step's "observed". */
    void note(String kind, String what) {
        String line = "+" + worldMs() + "ms " + what;
        Observer o = observers.get(kind);
        if (o != null) {
            synchronized (o.recent) {
                o.recent.addLast(line);
                while (o.recent.size() > RECENT) o.recent.removeFirst();
            }
        }
        synchronized (stepObserved) {
            Deque<String> d = stepObserved.computeIfAbsent(kind, k -> new ArrayDeque<>());
            d.addLast(line);
            while (d.size() > 20) d.removeFirst();
        }
    }

    /** Every text a component carries: its rendered string, then each translation key in its tree (args, siblings). */
    static List<String> texts(Component c) {
        List<String> out = new ArrayList<>();
        if (c == null) return out;
        out.add(c.getString());
        keys(c, out, 0);
        return out;
    }

    private static void keys(Component c, List<String> out, int depth) {
        if (c == null || depth > 8) return;
        if (c.getContents() instanceof TranslatableContents tc) {
            out.add(tc.getKey());
            for (Object a : tc.getArgs()) if (a instanceof Component ac) keys(ac, out, depth + 1);
        }
        for (Component s : c.getSiblings()) keys(s, out, depth + 1);
    }

    /** An exception for a report: a reflective call's own cause (not InvocationTargetException), with where it was thrown. */
    static String why(Throwable t) {
        while (t instanceof java.lang.reflect.InvocationTargetException && t.getCause() != null) t = t.getCause();
        StackTraceElement[] st = t.getStackTrace();
        return t + (st.length > 0 ? " at " + st[0] : "");
    }

    static String show(Component c) {
        List<String> t = texts(c);
        if (t.isEmpty()) return "";
        String s = "\"" + t.get(0) + "\"";
        return t.size() > 1 ? s + " " + t.subList(1, t.size()) : s;
    }

    /** match: a case-insensitive substring of any text, or /regex/ (case-insensitive find). */
    static boolean matches(String match, Collection<String> texts) {
        if (match == null || match.isEmpty()) return true;
        if (match.length() >= 2 && match.startsWith("/") && match.endsWith("/")) {
            Pattern p = Pattern.compile(match.substring(1, match.length() - 1), Pattern.CASE_INSENSITIVE);
            for (String t : texts) if (t != null && p.matcher(t).find()) return true;
            return false;
        }
        String m = match.toLowerCase(Locale.ROOT);
        for (String t : texts) if (t != null && t.toLowerCase(Locale.ROOT).contains(m)) return true;
        return false;
    }

    final class ScreenObs extends Observer {
        String last = "none";
        ScreenObs() { super("screen"); }
        String desc(Minecraft mc) {
            Screen s = mc.screen;
            return s == null ? "none" : s.getClass().getSimpleName() + " \"" + s.getTitle().getString() + "\"";
        }
        @Override void poll(PlaytestRunner r, Minecraft mc) {
            String d = desc(mc);
            if (!d.equals(last)) {
                note(name, "screen " + d);
                event("screen " + last + " -> " + d);
                last = d;
            }
        }
        @Override String holds(PlaytestRunner r, Minecraft mc, String match, int since) {
            Screen s = mc.screen;
            if (match.equalsIgnoreCase("none")) return s == null ? "no screen" : null;
            if (s == null) return null;
            List<String> t = new ArrayList<>(texts(s.getTitle()));
            t.add(s.getClass().getSimpleName());
            return matches(match, t) ? desc(mc) : null;
        }
    }

    /** Chat: every message the chat component received (system and player chat, death messages), with the tick. */
    final class ChatObs extends Observer {
        final List<Object[]> got = new ArrayList<>();     // {tick, List<String> texts, String shown}
        Object lastHead;
        String missing;
        ChatObs() { super("chat"); }
        @Override boolean isEvent() { return true; }
        @Override String unsupported(PlaytestRunner r, Minecraft mc) { return missing; }
        @Override void poll(PlaytestRunner r, Minecraft mc) {
            List<?> all = chatMessages(mc);
            if (all == null) { missing = "the chat component's message list (GuiMessage) was not found"; return; }
            missing = null;
            List<Object> fresh = new ArrayList<>();
            for (Object m : all) {
                if (m == lastHead) break;
                fresh.add(m);
            }
            if (!all.isEmpty()) lastHead = all.get(0);
            Collections.reverse(fresh);
            for (Object m : fresh) {
                Component c = R.componentOf(m);
                if (c == null) continue;
                got.add(new Object[]{r.tick, texts(c), show(c)});
                note(name, "chat " + show(c));
            }
            while (got.size() > 400) got.remove(0);
        }
        @Override String holds(PlaytestRunner r, Minecraft mc, String match, int since) {
            int from = Math.min(since, r.chatFromTick);
            for (int i = got.size() - 1; i >= 0; i--) {
                Object[] g = got.get(i);
                if ((int) g[0] < from) break;
                @SuppressWarnings("unchecked") List<String> t = (List<String>) g[1];
                if (matches(match, t)) return (String) g[2];
            }
            return null;
        }
        /** The first message received since tick that carries a death.* key and names the player, or null. */
        String deathOf(String player, int tick) {
            for (Object[] g : got) {
                if ((int) g[0] < tick) continue;
                @SuppressWarnings("unchecked") List<String> t = (List<String>) g[1];
                // the player is the VICTIM: a death message starts with its victim ("<player> was slain by ..."); one that
                // only names the player as the killer ("<mob> was destroyed by <player>") is a mob's death
                if (t.isEmpty() || !t.get(0).startsWith(player + " ")) continue;
                for (String k : t.subList(1, t.size())) if (k.startsWith("death.")) return k + " " + g[2];
            }
            return null;
        }

        /** The newest message carrying a death.* key received since tick, or null. */
        String deathSince(int tick) {
            for (int i = got.size() - 1; i >= 0; i--) {
                Object[] g = got.get(i);
                if ((int) g[0] < tick) break;
                @SuppressWarnings("unchecked") List<String> t = (List<String>) g[1];
                for (String k : t.subList(1, t.size())) if (k.startsWith("death.")) return k + " " + g[2];
            }
            return null;
        }
    }

    private List<?> chatMessages(Minecraft mc) {
        Object chat = R.reachable(mc, o -> o.getClass().getSimpleName().equals("ChatComponent"), "ChatComponent");
        if (chat == null) return null;
        for (Field f : R.fields(chat.getClass())) {
            if (!List.class.isAssignableFrom(f.getType())) continue;
            String g = f.getGenericType().getTypeName();
            if (g.endsWith("GuiMessage>")) {
                try { return new ArrayList<>((List<?>) f.get(chat)); } catch (Exception e) { return null; }
            }
        }
        return null;
    }

    /** Object holding Gui's title state (fields title, subtitle, titleTime), found once. */
    private Object titleHolder(Minecraft mc) {
        return R.reachable(mc, o -> R.field(o.getClass(), "titleTime") != null && R.field(o.getClass(), "title") != null, "title");
    }

    final class TitleObs extends Observer {
        String last = "";
        TitleObs() { super("title"); }
        @Override String unsupported(PlaytestRunner r, Minecraft mc) { return titleHolder(mc) == null ? "no GUI object with title/titleTime fields" : null; }
        List<Component> shown(Minecraft mc) {
            Object g = titleHolder(mc);
            List<Component> out = new ArrayList<>();
            if (g == null) return out;
            Object time = R.get(g, "titleTime");
            if (time instanceof Integer i && i <= 0) return out;
            for (String f : new String[]{"title", "subtitle"}) {
                if (R.get(g, f) instanceof Component c) out.add(c);
            }
            return out;
        }
        @Override void poll(PlaytestRunner r, Minecraft mc) {
            StringBuilder sb = new StringBuilder();
            for (Component c : shown(mc)) sb.append(show(c)).append(' ');
            String now = sb.toString().trim();
            if (!now.equals(last) && !now.isEmpty()) note(name, "title " + now);
            last = now;
        }
        @Override String holds(PlaytestRunner r, Minecraft mc, String match, int since) {
            for (Component c : shown(mc)) if (matches(match, texts(c))) return show(c);
            return null;
        }
    }

    final class ActionbarObs extends Observer {
        String last = "";
        ActionbarObs() { super("actionbar"); }
        Object holder(Minecraft mc) {
            return R.reachable(mc, o -> R.field(o.getClass(), "overlayMessageTime") != null, "actionbar");
        }
        @Override String unsupported(PlaytestRunner r, Minecraft mc) { return holder(mc) == null ? "no GUI object with overlayMessageString/Time fields" : null; }
        Component shown(Minecraft mc) {
            Object g = holder(mc);
            if (g == null) return null;
            Object time = R.get(g, "overlayMessageTime");
            if (time instanceof Integer i && i <= 0) return null;
            return R.get(g, "overlayMessageString") instanceof Component c ? c : null;
        }
        @Override void poll(PlaytestRunner r, Minecraft mc) {
            Component c = shown(mc);
            String now = c == null ? "" : show(c);
            if (!now.equals(last) && !now.isEmpty()) note(name, "actionbar " + now);
            last = now;
        }
        @Override String holds(PlaytestRunner r, Minecraft mc, String match, int since) {
            Component c = shown(mc);
            return c != null && matches(match, texts(c)) ? show(c) : null;
        }
    }

    final class BossbarObs extends Observer {
        String last = "";
        BossbarObs() { super("bossbar"); }
        Object overlay(Minecraft mc) { return R.reachable(mc, o -> o.getClass().getSimpleName().equals("BossHealthOverlay"), "BossHealthOverlay"); }
        @Override String unsupported(PlaytestRunner r, Minecraft mc) { return overlay(mc) == null ? "no BossHealthOverlay" : null; }
        List<Component> shown(Minecraft mc) {
            List<Component> out = new ArrayList<>();
            Object ov = overlay(mc);
            if (ov == null) return out;
            for (Field f : R.fields(ov.getClass())) {
                if (!Map.class.isAssignableFrom(f.getType())) continue;
                try {
                    for (Object ev : new ArrayList<>(((Map<?, ?>) f.get(ov)).values())) {
                        if (R.call(ev, "getName") instanceof Component c) out.add(c);
                    }
                } catch (Exception ignored) {
                }
            }
            return out;
        }
        @Override void poll(PlaytestRunner r, Minecraft mc) {
            StringBuilder sb = new StringBuilder();
            for (Component c : shown(mc)) sb.append(show(c)).append(' ');
            String now = sb.toString().trim();
            if (!now.equals(last) && !now.isEmpty()) note(name, "bossbar " + now);
            last = now;
        }
        @Override String holds(PlaytestRunner r, Minecraft mc, String match, int since) {
            for (Component c : shown(mc)) if (matches(match, texts(c))) return show(c);
            return null;
        }
    }

    /** The subtitle overlay's entries (subtitles are switched on for the run); a mod's own subtitle line in chat counts too. */
    final class SubtitleObs extends Observer {
        String last = "";
        SubtitleObs() { super("subtitle"); }
        Object overlay(Minecraft mc) { return R.reachable(mc, o -> o.getClass().getSimpleName().equals("SubtitleOverlay"), "SubtitleOverlay"); }
        @Override String unsupported(PlaytestRunner r, Minecraft mc) { return overlay(mc) == null ? "no SubtitleOverlay" : null; }
        List<Component> shown(Minecraft mc) {
            List<Component> out = new ArrayList<>();
            Object ov = overlay(mc);
            if (ov == null) return out;
            for (Field f : R.fields(ov.getClass())) {
                if (!List.class.isAssignableFrom(f.getType())) continue;
                try {
                    for (Object e : new ArrayList<>((List<?>) f.get(ov))) {
                        Component c = R.componentOf(e);
                        if (c != null) out.add(c);
                    }
                } catch (Exception ignored) {
                }
            }
            return out;
        }
        @Override void poll(PlaytestRunner r, Minecraft mc) {
            StringBuilder sb = new StringBuilder();
            for (Component c : shown(mc)) sb.append(show(c)).append(' ');
            String now = sb.toString().trim();
            if (!now.equals(last) && !now.isEmpty()) note(name, "subtitle " + now);
            last = now;
        }
        @Override String holds(PlaytestRunner r, Minecraft mc, String match, int since) {
            for (Component c : shown(mc)) if (matches(match, texts(c))) return show(c);
            String chat = observers.get("chat").holds(r, mc, match, since);
            return chat != null ? "(in chat) " + chat : null;
        }
        @Override String present(PlaytestRunner r, Minecraft mc, String match) {
            for (Component c : shown(mc)) if (matches(match, texts(c))) return show(c);
            return null;
        }
    }

    /** Every sound the SoundManager starts (a SoundEventListener), kept with its instance so "gone" can ask isActive. */
    final class SoundObs extends Observer {
        final List<Object[]> started = Collections.synchronizedList(new ArrayList<>());   // {tick, id, SoundInstance}
        String missing = "the sound listener was not installed yet";
        SoundObs() { super("sound"); }
        @Override String unsupported(PlaytestRunner r, Minecraft mc) {
            if (missing != null) return missing;
            Object engine = R.get(mc.getSoundManager(), "soundEngine");
            if (engine != null && Boolean.FALSE.equals(R.get(engine, "loaded"))) {
                return "the sound engine is not loaded (no audio device: the game logged 'Error starting SoundSystem'); on headless Linux "
                    + "start the client with ALSOFT_DRIVERS=null";
            }
            return null;
        }
        void install(Minecraft mc) {
            Object sm = mc.getSoundManager();
            Method add = R.method(sm.getClass(), "addListener", 1);
            if (add == null) { missing = "SoundManager has no addListener on this version"; return; }
            Class<?> iface = add.getParameterTypes()[0];
            InvocationHandler h = (proxy, m, args) -> {
                if (m.getDeclaringClass() == Object.class) return R.objectMethod(proxy, m, args, "playtest-sound-listener");
                if (args != null && args.length > 0 && args[0] instanceof SoundInstance si) {
                    Object id = R.call(si, "getLocation");
                    if (id == null) id = R.call(si, "getIdentifier");
                    String sid = String.valueOf(id);
                    Component sub = args.length > 1 && args[1] != null && R.call(args[1], "getSubtitle") instanceof Component c ? c : null;
                    started.add(new Object[]{tick, sid, si});
                    while (started.size() > 256) started.remove(0);
                    note(name, "sound " + sid + (sub != null ? " " + show(sub) : ""));
                }
                return R.defaultValue(m.getReturnType());
            };
            try {
                add.invoke(sm, Proxy.newProxyInstance(iface.getClassLoader(), new Class<?>[]{iface}, h));
                missing = null;
            } catch (Exception e) {
                missing = "adding a sound listener failed: " + e;
            }
        }
        boolean idMatches(String match, String id) {
            if (match.startsWith("/") && match.endsWith("/") && match.length() >= 2) return matches(match, List.of(id));
            String m = match.contains(":") || match.equals("*") ? match : "minecraft:" + match;
            if (m.endsWith("*")) return id.startsWith(m.substring(0, m.length() - 1));
            return id.equals(m);
        }
        boolean active(Minecraft mc, Object si) {
            Object a = R.call(mc.getSoundManager(), "isActive", si);
            return Boolean.TRUE.equals(a);
        }
        @Override void poll(PlaytestRunner r, Minecraft mc) { }
        @Override String holds(PlaytestRunner r, Minecraft mc, String match, int since) {
            synchronized (started) {
                for (int i = started.size() - 1; i >= 0; i--) {
                    Object[] s = started.get(i);
                    if (!idMatches(match, (String) s[1])) continue;
                    if ((int) s[0] >= since) return s[1] + " (started +" + ((int) s[0] - since) + "t)";
                    if (active(mc, s[2])) return s[1] + " (playing)";
                }
            }
            return null;
        }
        @Override String present(PlaytestRunner r, Minecraft mc, String match) {
            synchronized (started) {
                for (Object[] s : started) if (idMatches(match, (String) s[1]) && active(mc, s[2])) return s[1] + " (playing)";
            }
            return null;
        }
    }

    /** GLFW error codes that describe the test machine, never the game or a mod, so a playtest never fails on them.
     *  65547 GLFW_CURSOR_UNAVAILABLE: "X11: Standard cursor shape unavailable" -- a headless X display (Xvfb) has no
     *  cursor theme, and from 26.2 a screen sets a standard cursor shape (the pause menu does), so every such screen
     *  logged a GL ERROR block on CI while a player's display shows the cursor. Only the cursor's look is affected. */
    static final Set<Integer> ENV_GLFW_CODES = Set.of(65547);
    static final Pattern GLFW_CODE = Pattern.compile("^(\\d{5,6}): ");

    /** ERROR/FATAL log lines, and WARN lines that carry an exception, from a log4j appender on the root logger. */
    final class ErrorObs extends Observer {
        final List<Object[]> lines = Collections.synchronizedList(new ArrayList<>());   // {tick, text}
        String missing = "the log appender was not installed yet";
        ErrorObs() { super("error"); }
        @Override boolean isEvent() { return true; }
        @Override String unsupported(PlaytestRunner r, Minecraft mc) { return missing; }
        void install() {
            try {
                Class<?> lm = Class.forName("org.apache.logging.log4j.LogManager");
                Object ctx = lm.getMethod("getContext", boolean.class).invoke(null, false);
                Object conf = ctx.getClass().getMethod("getConfiguration").invoke(ctx);
                Object root = conf.getClass().getMethod("getRootLogger").invoke(conf);
                ClassLoader cl = ctx.getClass().getClassLoader();
                Class<?> app = Class.forName("org.apache.logging.log4j.core.Appender", false, cl);
                Class<?> state = Class.forName("org.apache.logging.log4j.core.LifeCycle$State", false, cl);
                Object started = enumValue(state, "STARTED");
                InvocationHandler h = (proxy, m, args) -> {
                    if (m.getDeclaringClass() == Object.class) return R.objectMethod(proxy, m, args, "playtest-errors");
                    switch (m.getName()) {
                        case "append" -> { record(args[0]); return null; }
                        case "getName" -> { return "smokeharness-playtest"; }
                        case "isStarted", "ignoreExceptions" -> { return true; }
                        case "isStopped" -> { return false; }
                        case "getState" -> { return started; }
                        default -> { return R.defaultValue(m.getReturnType()); }
                    }
                };
                Object proxy = Proxy.newProxyInstance(app.getClassLoader(), new Class<?>[]{app}, h);
                Method add = null;
                for (Method m : root.getClass().getMethods()) {
                    if (m.getName().equals("addAppender") && m.getParameterCount() == 3 && m.getParameterTypes()[0] == app) add = m;
                }
                if (add == null) { missing = "log4j LoggerConfig.addAppender not found"; return; }
                add.invoke(root, proxy, null, null);
                ctx.getClass().getMethod("updateLoggers").invoke(ctx);
                missing = null;
            } catch (Throwable t) {
                missing = "installing a log4j appender failed: " + t;
            }
        }
        void record(Object ev) {
            try {
                String level = String.valueOf(R.call(ev, "getLevel"));
                Object thrown = R.call(ev, "getThrown");
                boolean err = level.equals("ERROR") || level.equals("FATAL");
                if (!err && !(level.equals("WARN") && thrown != null)) return;
                Object msg = R.call(ev, "getMessage");
                String text = "[" + level + "] [" + R.call(ev, "getLoggerName") + "] " + (msg == null ? "" : R.call(msg, "getFormattedMessage"))
                    + (thrown != null ? " -- " + thrown : "");
                if (text.contains(TAG + ":")) return;   // our own report
                glfwReport(String.valueOf(R.call(ev, "getLoggerName")), msg == null ? "" : String.valueOf(R.call(msg, "getFormattedMessage")), text);
            } catch (Throwable ignored) {
            }
        }

        /** A GLFW error the game reports as three Window-logger lines -- "########## GL ERROR ##########", "@ <where>",
         *  "<code>: <description>" -- is judged by its code line: the first two are held until it arrives. A code in
         *  ENV_GLFW_CODES is the test machine's, never the game's or a mod's: all three are kept as ENVIRONMENT lines,
         *  listed in the report, never counted against a step. Any other line (or code) is recorded as before. */
        private final List<Object[]> glfwPending = new ArrayList<>();
        private synchronized void glfwReport(String logger, String message, String text) {
            boolean window = logger.endsWith("blaze3d.platform.Window");
            if (window && (message.startsWith("########## GL ERROR") || message.startsWith("@ ") && !glfwPending.isEmpty())) {
                glfwPending.add(new Object[]{tick, text, false});
                return;
            }
            Matcher code = window && !glfwPending.isEmpty() ? GLFW_CODE.matcher(message) : null;
            boolean env = code != null && code.find() && ENV_GLFW_CODES.contains(Integer.parseInt(code.group(1)));
            for (Object[] l : glfwPending) add((int) l[0], (String) l[1], env);
            glfwPending.clear();
            add(tick, text, env);
        }

        private void add(int at, String text, boolean env) {
            lines.add(new Object[]{at, text, env});
            while (lines.size() > 400) lines.remove(0);
            note(name, (env ? "(environment) " : "") + (text.length() > 300 ? text.substring(0, 300) + "..." : text));
        }

        boolean allowed(String text) {
            for (Pattern p : globalAllow) if (p.matcher(text).find()) return true;
            for (Pattern p : stepAllow) if (p.matcher(text).find()) return true;
            return false;
        }
        List<String> since(int tick, boolean includeAllowed) {
            List<String> out = new ArrayList<>();
            synchronized (lines) {
                for (Object[] l : lines) {
                    if ((int) l[0] < tick) continue;
                    String t = (String) l[1];
                    if (l.length > 2 && Boolean.TRUE.equals(l[2])) { if (includeAllowed) out.add(t + " (environment: the test machine's, not counted)"); }
                    else if (allowed(t)) { if (includeAllowed) out.add(t + " (allowed)"); } else out.add(t);
                }
            }
            return out;
        }
        @Override void poll(PlaytestRunner r, Minecraft mc) { }
        @Override String holds(PlaytestRunner r, Minecraft mc, String match, int since) {
            for (String t : since(Math.min(since, r.stepStartTick), false)) {
                if (match.isEmpty() || match.equals("*") || matches(match, List.of(t))) return t;
            }
            return null;
        }
    }

    // ═══════════════════════════════════════════════════════════════════════════════════ running
    int tick = 0;
    int stepStartTick = 0;
    int chatFromTick = 0;
    private long worldStartMs = 0L;
    private int stepIdx = 0, opIdx = 0;
    private Op current;
    private boolean stepFailed = false;
    private String stepDetail = "";
    private long stepStartMs, lineStartMs;
    private final List<Pattern> stepAllow = new ArrayList<>();
    private final Map<String, Deque<String>> stepObserved = new LinkedHashMap<>();
    private final List<JsonObject> stepLines = new ArrayList<>();
    private final List<String> stepShots = new ArrayList<>();
    private final List<JsonObject> stepResults = new ArrayList<>();
    private final JsonArray events = new JsonArray();
    private final List<Shot> pendingShots = new ArrayList<>();
    private int shotIndex = 0;
    private int passed = 0;
    private boolean stopRequested = false;
    private boolean done = false;
    private boolean verdict = false;
    private enum Stage { SETUP, LINES, ENDING, FINISHED }
    private Stage stage = Stage.SETUP;
    private int endingTicks;
    private final List<String> setupCommands = new ArrayList<>();
    private volatile CmdResult setupRes;
    Entity aimed;
    private Object deadPlayer;
    private int deathTick = -1;
    private boolean respawnPending = false;

    long worldMs() { return worldStartMs == 0 ? 0 : System.currentTimeMillis() - worldStartMs; }

    void event(String what) {
        JsonObject e = new JsonObject();
        e.addProperty("ms", worldMs());
        e.addProperty("what", what);
        events.add(e);
    }

    /** The player is in the world: set the client up for a deterministic run and start the setup commands. */
    void begin(Minecraft mc) {
        worldStartMs = System.currentTimeMillis();
        try { Files.createDirectories(out); } catch (IOException e) { say(TAG + ": cannot create " + out + ": " + e); }
        registerObservers();
        ((ErrorObs) observers.get("error")).install();
        ((SoundObs) observers.get("sound")).install(mc);
        mc.options.pauseOnLostFocus = false;
        mc.options.showSubtitles().set(true);
        forceVolumes(mc);
        if (!mentionsImmediateRespawn) {
            // Death is handled by respawning at once; the gamerule's name changed in 1.21.11, so try both spellings.
            setupCommands.add("gamerule doImmediateRespawn true|gamerule minecraft:immediate_respawn true|gamerule immediate_respawn true");
        }
        say(TAG + ": script " + script + " (" + steps.size() + " step(s), intent: " + (intent.isEmpty() ? "-" : intent) + "), output " + out);
        event("world entered");
    }

    private void forceVolumes(Minecraft mc) {
        try {
            Class<?> ss = Class.forName("net.minecraft.sounds.SoundSource");
            Method m = R.method(mc.options.getClass(), "getSoundSourceOptionInstance", 1);
            if (m == null) return;
            for (Object src : ss.getEnumConstants()) {
                Object opt = m.invoke(mc.options, src);
                Object v = R.call(opt, "get");
                String n = ((Enum<?>) src).name();
                if (v instanceof Double d && (d < 0.05 || n.equals("MASTER") || n.equals("MUSIC")) && d < 1.0) {
                    R.call(opt, "set", 1.0);
                }
            }
        } catch (Throwable t) {
            say(TAG + ": could not raise the sound volumes: " + t);
        }
    }

    /** One client tick; true when the run is over (the verdict is then in {@link #passed()}). */
    boolean tick(Minecraft mc) {
        if (done) return true;
        tick++;
        for (Observer o : observers.values()) {
            try { o.poll(this, mc); } catch (Throwable ignored) { }
        }
        handleDeath(mc);
        switch (stage) {
            case SETUP -> setup(mc);
            case LINES -> lines(mc);
            case ENDING -> ending(mc);
            case FINISHED -> { }
        }
        return done;
    }

    private void setup(Minecraft mc) {
        if (setupRes == null && !setupCommands.isEmpty() && !"running".equals(setupState)) {
            String[] alts = setupCommands.get(0).split("\\|");
            setupState = "running";
            runCommand(mc, alts[setupAlt], x -> setupRes = x);
            return;
        }
        if ("running".equals(setupState)) {
            CmdResult x = setupRes;
            if (x == null) return;
            String[] alts = setupCommands.get(0).split("\\|");
            if (Boolean.TRUE.equals(x.success)) {
                event("setup: /" + alts[setupAlt]);
            } else if (setupAlt + 1 < alts.length) {
                setupAlt++; setupRes = null; setupState = ""; return;
            } else {
                event("setup: no immediate-respawn gamerule accepted (" + x.said() + "); deaths are respawned by the runner");
            }
            setupCommands.remove(0); setupAlt = 0; setupRes = null; setupState = "";
            return;
        }
        if (!setupCommands.isEmpty()) return;
        if (steps.isEmpty()) {
            finishRun(false, "the script has no steps");
            return;
        }
        stage = Stage.LINES;
        startStep(mc);
    }

    private String setupState = "";
    private int setupAlt = 0;

    private void startStep(Minecraft mc) {
        Step s = steps.get(stepIdx);
        opIdx = 0;
        current = null;
        stepFailed = false;
        stepDetail = "";
        stepStartTick = tick;
        // chat in the first step counts from the join: what a mod says as he arrives (a welcome, a first-join book) can
        // land while the runner's own setup commands run, before the first step starts, and an @expect missed it
        chatFromTick = stepIdx == 0 ? 0 : tick;
        stepStartMs = worldMs();
        stepAllow.clear();
        if (stepIdx > 0) synchronized (stepObserved) { stepObserved.clear(); }
        stepLines.clear();
        stepShots.clear();
        say(TAG + ": STEP " + s.n + " " + s.name + " -- started" + (s.intent.isEmpty() ? "" : " (" + s.intent + ")"));
    }

    static final int SETTLE_TICKS = 10;
    private int settle = 0;

    /** Before an input line (a key, click, typing, aim or fight), a loading screen still up (the level loading after
     *  the join, a dimension change) is waited out, up to LOAD_WAIT_TICKS: on a busy runner the first key.use landed on
     *  the level screen and the press was lost (#396). Only a loading screen: a menu a script opened stays its own. */
    static final int LOAD_WAIT_TICKS = 1200;
    private int loadWait = 0;

    static boolean isInput(Op op) {
        return op instanceof KeyOp || op instanceof ClickOp || op instanceof TypeOp || op instanceof AimOp || op instanceof FightOp
                || op instanceof MineOp;
    }

    static boolean loadingScreen(Screen sc) {
        return sc != null && sc.getClass().getName().startsWith("net.minecraft.client.gui.screens.")
                && LOADING_SCREEN.matcher(sc.getClass().getSimpleName()).matches();
    }

    /** Vanilla's loading screens across 1.21.x and 26.x; a mod's screen never matches (its package is its own). */
    static final Pattern LOADING_SCREEN = Pattern.compile(
            "(?:LevelLoading|ReceivingLevel|DownloadingTerrain|Progress|GenericMessage|GenericDirtMessage|Connect)Screen");

    private void lines(Minecraft mc) {
        Step s = steps.get(stepIdx);
        // a few ops finish in start(): run up to 16 such in one tick, so header-ish lines cost nothing
        for (int guard = 0; guard < 16; guard++) {
            if (current == null) {
                if (opIdx >= s.ops.size() || stopRequested) {
                    // the end-of-step frame waits SETTLE_TICKS: an item just put in hand is still rising into view one
                    // tick after its command (measured: a bare arm in every "get the sword" frame), and a chat line
                    // or a mob's move needs a few ticks to show
                    if (settle < SETTLE_TICKS && !stopRequested) { settle++; return; }
                    settle = 0;
                    endStep(mc);
                    return;
                }
                Op next = s.ops.get(opIdx);
                if (isInput(next) && (mc.player == null || loadingScreen(mc.screen)) && loadWait < LOAD_WAIT_TICKS) {
                    if (loadWait++ == 0)
                        say(TAG + ":   [" + next.no + "] waiting for " + (mc.screen == null ? "the player" : mc.screen.getClass().getSimpleName())
                                + " before this input (up to " + LOAD_WAIT_TICKS / 20 + "s)");
                    return;
                }
                if (loadWait > 0) {
                    say(TAG + ":   [" + next.no + "] " + (loadWait >= LOAD_WAIT_TICKS ? "still loading after " : "loaded after ")
                            + loadWait + " ticks");
                    loadWait = 0;
                }
                current = next;
                lineStartMs = worldMs();
                say(TAG + ":   [" + current.no + "] " + current.text);
                Res r;
                try { r = current.start(this, mc); } catch (Throwable t) { r = fail("threw " + why(t)); }
                if (r == null) return;
                if (!lineDone(mc, r)) return;
                continue;
            }
            Res r;
            try { r = current.tick(this, mc); } catch (Throwable t) { r = fail("threw " + why(t)); }
            if (r == null) return;
            if (!lineDone(mc, r)) return;
        }
    }

    /** Record a finished line; false when the step stops here. */
    private boolean lineDone(Minecraft mc, Res r) {
        current.stop(this, mc);
        JsonObject l = new JsonObject();
        l.addProperty("line", current.no);
        l.addProperty("text", current.text);
        l.addProperty("verdict", r.ok ? "PASS" : "FAIL");
        l.addProperty("detail", r.detail);
        l.addProperty("ms", worldMs());
        l.addProperty("took_ms", worldMs() - lineStartMs);
        stepLines.add(l);
        if (!r.ok) {
            say(TAG + ":   [" + current.no + "] FAIL -- " + r.detail);
            stepFailed = true;
            stepDetail = "line " + current.no + ": " + current.text + " -- " + r.detail;
            Shot sh = takeShot(mc, "step-" + steps.get(stepIdx).n + "-fail");
            stepShots.add(sh.file);
            current = null;
            endStep(mc);
            return false;
        }
        if (current instanceof ShotOp so) stepShots.add(so.shot.file);
        if (!r.detail.isEmpty()) say(TAG + ":   [" + current.no + "] ok -- " + r.detail);
        current = null;
        opIdx++;
        return true;
    }

    private void endStep(Minecraft mc) {
        Step s = steps.get(stepIdx);
        ErrorObs eo = (ErrorObs) observers.get("error");
        List<String> errs = eo.missing == null ? eo.since(stepStartTick, true) : List.of("(errors not observable: " + eo.missing + ")");
        if (!stepFailed && eo.missing == null) {
            List<String> bad = eo.since(stepStartTick, false);
            if (!bad.isEmpty()) {
                stepFailed = true;
                stepDetail = bad.size() + " new ERROR log line(s) in the step (allow with @allow error <regex>): " + bad.get(0);
            }
        }
        Shot end = takeShot(mc, "step-" + s.n + "-end");
        stepShots.add(end.file);
        if (!stepFailed) {
            passed++;
            stepDetail = s.ops.size() + " line(s)" + (stopRequested ? " (stopped by @end)" : "");
        }
        say(TAG + ": STEP " + s.n + " " + s.name + ": " + (stepFailed ? "FAIL" : "PASS") + " -- " + stepDetail);
        JsonObject j = new JsonObject();
        j.addProperty("n", s.n);
        j.addProperty("name", s.name);
        j.addProperty("intent", s.intent);
        j.addProperty("verdict", stepFailed ? "FAIL" : "PASS");
        j.addProperty("detail", stepDetail);
        j.addProperty("started_ms", stepStartMs);
        j.addProperty("ended_ms", worldMs());
        JsonArray ls = new JsonArray();
        for (JsonObject l : stepLines) ls.add(l);
        j.add("lines", ls);
        JsonObject obs = new JsonObject();
        synchronized (stepObserved) {
            for (Map.Entry<String, Deque<String>> e : stepObserved.entrySet()) {
                JsonArray a = new JsonArray();
                for (String x : e.getValue()) a.add(x);
                obs.add(e.getKey(), a);
            }
        }
        j.add("observed", obs);
        JsonArray sh = new JsonArray();
        for (String f : stepShots) sh.add(f);
        j.add("shots", sh);
        JsonArray er = new JsonArray();
        for (String e : errs) er.add(e);
        j.add("errors", er);
        stepResults.add(j);
        writeJson(null);
        boolean failed = stepFailed;
        stepIdx++;
        if (stepIdx >= steps.size() || stopRequested || (failed && !continueOnFail)) {
            stage = Stage.ENDING;
            endingTicks = 0;
            return;
        }
        startStep(mc);
    }

    private void ending(Minecraft mc) {
        boolean waiting = false;
        for (Shot s : pendingShots) if (!s.done) waiting = true;
        if (waiting && ++endingTicks < 200) return;
        finishRun(passed == steps.size(), null);
    }

    private void finishRun(boolean ok, String why) {
        if (current != null) {
            try { current.stop(this, Minecraft.getInstance()); } catch (Throwable ignored) { }
        }
        verdict = ok;
        done = true;
        stage = Stage.FINISHED;
        writeJson(why);
        say(TAG + ": " + (ok ? "PASS" : "FAIL") + " -- " + passed + "/" + steps.size() + " steps" + (why != null ? " (" + why + ")" : "")
            + "; result " + out.resolve("playtest-result.json"));
    }

    boolean passed() { return verdict; }

    String summary() {
        return "playtest " + script.getFileName() + ": " + passed + "/" + steps.size() + " steps passed (" + out.resolve("playtest-result.json") + ")";
    }

    /** Fail the whole run before any step ran (no world, a lost player): still writes the JSON. */
    void abort(String why) {
        if (worldStartMs == 0) worldStartMs = System.currentTimeMillis();
        finishRun(false, why);
    }

    private void writeJson(String why) {
        try {
            Files.createDirectories(out);
            JsonObject root = new JsonObject();
            root.addProperty("script", script.toString());
            root.addProperty("intent", intent);
            boolean finished = done;
            // mid-run (rewritten at every step end) the verdict is FAIL until the run finishes: a client that dies mid-run failed
            root.addProperty("verdict", finished && verdict ? "PASS" : "FAIL");
            root.addProperty("finished", finished);
            if (why != null) root.addProperty("detail", why);
            root.addProperty("passed", passed);
            root.addProperty("total", steps.size());
            root.addProperty("continue_on_fail", continueOnFail);
            root.addProperty("out", out.toString());
            JsonArray st = new JsonArray();
            for (JsonObject j : stepResults) st.add(j);
            for (int i = stepResults.size(); i < steps.size(); i++) {
                if (!finished) break;
                JsonObject j = new JsonObject();
                j.addProperty("n", steps.get(i).n);
                j.addProperty("name", steps.get(i).name);
                j.addProperty("intent", steps.get(i).intent);
                j.addProperty("verdict", "SKIPPED");
                j.addProperty("detail", "not run: an earlier step failed and the script has no @continue-on-fail");
                j.addProperty("started_ms", -1);
                j.addProperty("ended_ms", -1);
                j.add("lines", new JsonArray());
                j.add("observed", new JsonObject());
                j.add("shots", new JsonArray());
                j.add("errors", new JsonArray());
                st.add(j);
            }
            root.add("steps", st);
            root.add("events", events);
            String text = new GsonBuilder().setPrettyPrinting().disableHtmlEscaping().create().toJson(root);
            Path tmp = out.resolve("playtest-result.json.tmp");
            Files.write(tmp, text.getBytes(StandardCharsets.UTF_8));
            Files.move(tmp, out.resolve("playtest-result.json"), StandardCopyOption.REPLACE_EXISTING);
        } catch (Throwable t) {
            say(TAG + ": could not write playtest-result.json: " + t);
        }
    }

    // ═══════════════════════════════════════════════════════════════════════════════════ death
    private void handleDeath(Minecraft mc) {
        var p = mc.player;
        if (p == null) return;
        // The death message about the player is the one sign every version gives: with immediate respawn the client can
        // be handed its new player before it ever saw health 0 (measured on 1.21.4, 1.21.5 and 26.1.2).
        String dm = ((ChatObs) observers.get("chat")).deathOf(p.getName().getString(), lastDeathScan);
        lastDeathScan = tick;
        if (dm != null && tick - lastDeathEvent > 40) {
            lastDeathEvent = tick;
            deathRecorded = true;
            event("death at step " + currentStepNo() + ": " + dm);
            note("death", dm);
            say(TAG + ": event player died at step " + currentStepNo() + ": " + dm);
        }
        if (p.isDeadOrDying() && p != deadPlayer) {
            deadPlayer = p;
            deathTick = tick;
            respawnPending = true;
            deathRecorded = tick - lastDeathEvent <= 40;
            if (!deathRecorded) say(TAG + ": event player died at step " + currentStepNo());
            return;
        }
        if (!respawnPending) return;
        if (p == deadPlayer) {
            // a few ticks for the kill packet (its death message), then respawn; again every 2 s while still dead
            int since = tick - deathTick;
            if (since == 5 || (since > 5 && since % 40 == 0)) {
                if (!deathRecorded) recordDeath(mc);
                p.respawn();
            }
            return;
        }
        if (!p.isDeadOrDying()) {
            if (!deathRecorded) recordDeath(mc);
            respawnPending = false;
            if (mc.screen instanceof DeathScreen) mc.setScreen(null);
            event("respawned at step " + currentStepNo());
            say(TAG + ": event player respawned at step " + currentStepNo());
        }
    }

    private boolean deathRecorded = false;
    private int lastDeathScan = 0, lastDeathEvent = -1000;

    private void recordDeath(Minecraft mc) {
        deathRecorded = true;
        lastDeathEvent = tick;
        String cause = deathCause(mc);
        event("death at step " + currentStepNo() + ": " + cause);
        note("death", cause);
    }

    private String deathCause(Minecraft mc) {
        if (mc.screen instanceof DeathScreen ds && R.get(ds, "causeOfDeath") instanceof Component c) return show(c);
        String chat = ((ChatObs) observers.get("chat")).deathSince(deathTick - 2);
        return chat != null ? chat : "(no death message seen)";
    }

    private int currentStepNo() { return stepIdx < steps.size() ? steps.get(stepIdx).n : steps.size(); }

    // ═══════════════════════════════════════════════════════════════════════════════════ commands
    /** Run a command as the player on the integrated server (its own command source, so the result and failure text come back). */
    /** The block at pos in his dimension, as the SERVER has it: "" for air, the block's id ("minecraft:oak_log"), or
     *  "?<why>" when it cannot be read. */
    void serverBlock(Minecraft mc, net.minecraft.core.BlockPos pos, Consumer<String> done) {
        IntegratedServer server = mc.getSingleplayerServer();
        if (server == null || mc.level == null) { done.accept("?no integrated server"); return; }
        Object dim = mc.level.dimension();
        server.execute(() -> {
            String out = "?the server has no level " + dim;
            try {
                for (net.minecraft.server.level.ServerLevel level : server.getAllLevels()) {
                    if (!level.dimension().equals(dim)) continue;
                    var st = level.getBlockState(pos);
                    // Block.toString() is "Block{<id>}" on every version; no registry type named
                    out = st.isAir() ? "" : st.getBlock().toString().replaceAll("^Block\\{(.*)\\}$", "$1");
                }
            } catch (Throwable t) {
                out = "?" + t;
            }
            done.accept(out);
        });
    }

    /** The floor of the start piece of structure `what` whose start is in the chunk at block (x, z) in dimension dim:
     *  {x, y, z} at the centre of its box, one block above its bottom; {} when that chunk records no start of `what`.
     *  Only `what`'s own start: the chunk can also hold another structure's (measured: a mineshaft's, underground,
     *  outside the village asked for); a tag (#...) takes the start of any structure in that tag (#minecraft:village:
     *  village_plains, village_desert, ...). */
    void startPiece(Minecraft mc, String dim, String what, int x, int z, Consumer<int[]> done) {
        boolean tag = what.startsWith("#");
        String id = tag ? what.substring(1) : what;
        String want = id.contains(":") ? id : "minecraft:" + id;
        IntegratedServer server = mc.getSingleplayerServer();
        if (server == null) { done.accept(new int[0]); return; }
        server.execute(() -> {
            int[] out = new int[0];
            try {
                for (net.minecraft.server.level.ServerLevel level : server.getAllLevels()) {
                    if (!level.dimension().toString().contains(dim + "]")) continue;
                    net.minecraft.world.level.ChunkPos cp = new net.minecraft.world.level.ChunkPos(x >> 4, z >> 4);
                    // by reflection: startsForStructure(ChunkPos, Predicate) until 26.2, (int chunkX, int chunkZ, Predicate) on 26.3
                    java.util.function.Predicate<Object> mine = st -> tag ? structureTags(level, st).contains(want)
                                                                          : want.equals(structureId(level, st));
                    Object starts = R.call(level.structureManager(), "startsForStructure", cp, mine);
                    if (starts == null) starts = R.call(level.structureManager(), "startsForStructure", x >> 4, z >> 4, mine);
                    if (!(starts instanceof List<?> list)) continue;
                    for (Object o : list) {
                        if (!(o instanceof net.minecraft.world.level.levelgen.structure.StructureStart start)
                            || !start.isValid() || start.getPieces().isEmpty()) continue;
                        var box = start.getPieces().get(0).getBoundingBox();
                        out = new int[]{(box.minX() + box.maxX()) / 2, box.minY() + 1, (box.minZ() + box.maxZ()) / 2};
                        break;
                    }
                }
            } catch (Throwable t) {
                LOG.warn("{}: start piece lookup failed: {}", TAG, t.toString());
            }
            done.accept(out);
        });
    }

    /** A structure's registry id ("ns:path"), or null. By reflection: the structure registry is lookupOrThrow's Registry
     *  from 1.21.2, registryOrThrow's on 1.21.1 (where lookupOrThrow's lookup has no getKey). */
    static String structureId(net.minecraft.server.level.ServerLevel level, Object structure) {
        Object key = R.call(R.call(level.registryAccess(), "lookupOrThrow", Registries.STRUCTURE), "getKey", structure);
        if (key == null) key = R.call(R.call(level.registryAccess(), "registryOrThrow", Registries.STRUCTURE), "getKey", structure);
        return key == null ? null : key.toString();
    }

    /** The ids ("ns:path") of the tags a structure is in, or none. By reflection, as structureId: the registry's
     *  wrapAsHolder(structure).tags(), each TagKey's location(). */
    static Set<String> structureTags(net.minecraft.server.level.ServerLevel level, Object structure) {
        Set<String> out = new java.util.HashSet<>();
        Object holder = R.call(R.call(level.registryAccess(), "lookupOrThrow", Registries.STRUCTURE), "wrapAsHolder", structure);
        if (holder == null) holder = R.call(R.call(level.registryAccess(), "registryOrThrow", Registries.STRUCTURE), "wrapAsHolder", structure);
        if (holder != null && R.call(holder, "tags") instanceof java.util.stream.Stream<?> tags)
            tags.forEach(t -> { Object loc = R.call(t, "location"); if (loc != null) out.add(loc.toString()); });
        return out;
    }

    void runCommand(Minecraft mc, String cmd, Consumer<CmdResult> done) {
        IntegratedServer server = mc.getSingleplayerServer();
        CmdResult res = new CmdResult();
        if (server == null || mc.player == null) {
            res.success = false;
            res.messages.add("no integrated server / player");
            done.accept(res);
            return;
        }
        UUID id = mc.player.getUUID();
        server.execute(() -> {
            try {
                ServerPlayer sp = server.getPlayerList().getPlayer(id);
                if (sp == null) {
                    res.success = false;
                    res.messages.add("the server has no such player");
                } else {
                    CommandSourceStack src = sp.createCommandSourceStack().withSource(sink(sp, res.messages))
                        .withCallback((ok, n) -> {
                            res.success = Boolean.TRUE.equals(res.success) || ok;
                            res.value += n;
                        });
                    server.getCommands().performPrefixedCommand(src, cmd);
                }
            } catch (Throwable t) {
                res.success = false;
                res.messages.add("threw " + t);
            }
            done.accept(res);
        });
    }

    /** A command source that keeps every message the command sends (its failure text) and shows it to the player too. */
    private static CommandSource sink(ServerPlayer sp, List<String> into) {
        InvocationHandler h = (proxy, m, args) -> {
            if (m.getDeclaringClass() == Object.class) return R.objectMethod(proxy, m, args, "playtest-command-source");
            if (args != null && args.length == 1 && args[0] instanceof Component c) {
                into.add(c.getString());
                sp.sendSystemMessage(c);
                return null;
            }
            if (m.getReturnType() == boolean.class) return m.getName().startsWith("accepts");
            return R.defaultValue(m.getReturnType());
        };
        return (CommandSource) Proxy.newProxyInstance(CommandSource.class.getClassLoader(), new Class<?>[]{CommandSource.class}, h);
    }

    /** Is the entity with this UUID in some level and alive (not removed, not dying)? */
    void entityAlive(Minecraft mc, String uuid, Consumer<Boolean> done) {
        IntegratedServer server = mc.getSingleplayerServer();
        if (server == null) { done.accept(false); return; }
        server.execute(() -> {
            boolean a = false;
            try {
                UUID u = UUID.fromString(uuid);
                for (net.minecraft.server.level.ServerLevel level : server.getAllLevels()) {
                    Entity e = level.getEntity(u);
                    if (e != null) { a = e.isAlive(); break; }
                }
            } catch (Throwable t) {
                LOG.warn("{}: alive check of {} failed: {}", TAG, uuid, t.toString());
            }
            done.accept(a);
        });
    }

    /** The UUIDs of the entities a selector matches now (on the server, as the player), in its own order. */
    void selectUuids(Minecraft mc, String selector, Consumer<List<String>> done, Consumer<String> failed) {
        IntegratedServer server = mc.getSingleplayerServer();
        UUID id = mc.player.getUUID();
        server.execute(() -> {
            try {
                ServerPlayer sp = server.getPlayerList().getPlayer(id);
                var sel = EntityArgument.entities().parse(new StringReader(selector));
                List<String> out = new ArrayList<>();
                for (Entity e : sel.findEntities(sp.createCommandSourceStack())) out.add(e.getUUID().toString());
                done.accept(out);
            } catch (Throwable t) {
                failed.accept(t.getMessage() != null ? t.getMessage() : t.toString());
            }
        });
    }

    /** Resolve an entity selector on the server as the player: {id, x, y, z, alive 1|0} per entity, or the server's error. */
    void selectEntities(Minecraft mc, String selector, Consumer<List<double[]>> done, Consumer<String> failed) {
        IntegratedServer server = mc.getSingleplayerServer();
        UUID id = mc.player.getUUID();
        server.execute(() -> {
            try {
                ServerPlayer sp = server.getPlayerList().getPlayer(id);
                var sel = EntityArgument.entities().parse(new StringReader(selector));
                List<double[]> out = new ArrayList<>();
                for (Entity e : sel.findEntities(sp.createCommandSourceStack())) {
                    out.add(new double[]{e.getId(), e.getX(), e.getY(), e.getZ(), e.isAlive() ? 1 : 0});
                }
                done.accept(out);
            } catch (Throwable t) {
                failed.accept(t.getMessage() != null ? t.getMessage() : t.toString());
            }
        });
    }

    // ═══════════════════════════════════════════════════════════════════════════════════ aim
    static String typeId(Entity e) {
        return String.valueOf(EntityType.getKey(e.getType()));
    }

    Res aimAt(Minecraft mc, Entity e) {
        Vec3 target = e instanceof LivingEntity ? e.getEyePosition() : e.getBoundingBox().getCenter();
        lookAt(mc.player, target);
        aimed = e;
        String crosshair = pickDesc(mc);
        note("aim", "aimed at " + typeId(e) + " #" + e.getId() + "; crosshair " + crosshair);
        return pass(String.format(Locale.ROOT, "aimed at %s #%d, %.1f blocks; crosshair %s", typeId(e), e.getId(),
            Math.sqrt(e.distanceToSqr(mc.player)), crosshair));
    }

    /** Hit this entity the way the attack key does on it, and swing the arm. */
    void strike(Minecraft mc, Entity e) {
        mc.gameMode.attack(mc.player, e);
        R.call(mc.player, "swing", InteractionHand.MAIN_HAND);   // cosmetic; 26.3's swing takes more arguments
    }

    /** How far he reaches to hit an entity (by reflection: not named alike on every version), else the classic 3. */
    static double reach(Entity p) {
        Object v = R.call(p, "entityInteractionRange");
        return v instanceof Double d ? d : 3.0;
    }

    /** A key mapping by its name (key.forward, key.jump, a mod's own), or null. */
    static KeyMapping mapping(Minecraft mc, String name) {
        for (KeyMapping k : mc.options.keyMappings) if (k.getName().equals(name)) return k;
        return null;
    }

    static void lookAt(Entity p, Vec3 target) {
        Vec3 eye = p.getEyePosition();
        double dx = target.x() - eye.x(), dy = target.y() - eye.y(), dz = target.z() - eye.z();
        float yaw = (float) (Math.toDegrees(Math.atan2(dz, dx)) - 90.0);
        float pitch = (float) (-Math.toDegrees(Math.atan2(dy, Math.sqrt(dx * dx + dz * dz))));
        setRot(p, yaw, pitch);
    }

    static void setRot(Entity p, float yaw, float pitch) {
        p.setYRot(yaw);
        p.setXRot(pitch);
        p.yRotO = yaw;
        p.xRotO = pitch;
        if (p instanceof LivingEntity le) {
            le.setYHeadRot(yaw);
            le.yHeadRotO = yaw;
        }
    }

    /** Re-pick the crosshair target now (the game does it each tick; this makes it current for the next key). */
    void pick(Minecraft mc) {
        try {
            Method m = R.method(mc.gameRenderer.getClass(), "pick", 1);
            if (m != null) m.invoke(mc.gameRenderer, 1.0F);
        } catch (Throwable ignored) {
        }
    }

    String pickDesc(Minecraft mc) {
        pick(mc);
        HitResult hr = mc.hitResult;
        if (hr instanceof EntityHitResult ehr) return "on " + typeId(ehr.getEntity()) + " #" + ehr.getEntity().getId();
        return hr == null ? "on nothing" : "on " + hr.getType().name().toLowerCase(Locale.ROOT);
    }

    // ═══════════════════════════════════════════════════════════════════════════════════ screenshots
    static final class Shot {
        String file, path, error;
        volatile boolean done;
    }

    Shot takeShot(Minecraft mc, String label) {
        Shot shot = new Shot();
        int idx = ++shotIndex;
        shot.file = String.format(Locale.ROOT, "%02d-%s.png", idx, label);
        Path dest = out.resolve(shot.file);
        shot.path = dest.toString();
        pendingShots.add(shot);
        String name = "playtest-" + UUID.randomUUID().toString().substring(0, 8) + "-" + label;
        Path written = mc.gameDirectory.toPath().resolve("screenshots").resolve("gatec-" + name + ".png");
        try {
            // The shape of the neoforge-mod template's shot(): the version rename tables (1.21.8's downscale argument,
            // 26.2's render target) anchor on it. The callback runs once the file is written.
            net.minecraft.client.Screenshot.grab(mc.gameDirectory, "gatec-" + name + ".png",
                mc.getMainRenderTarget(), msg -> {
                    try {
                        Files.createDirectories(dest.getParent());
                        Files.move(written, dest, StandardCopyOption.REPLACE_EXISTING);
                    } catch (Throwable t) {
                        shot.error = "not written (" + (msg == null ? "" : msg.getString()) + "): " + t;
                    }
                    shot.done = true;
                });
            say(TAG + ":   [SHOT] " + dest);
        } catch (Throwable t) {
            shot.error = "screenshot threw " + t;
            shot.done = true;
        }
        return shot;
    }

    // ═══════════════════════════════════════════════════════════════════════════════════ world
    /** The flat world preset's dimensions (the playtest's default world: deterministic terrain, fixed seed). */
    static WorldDimensions flatDimensions(net.minecraft.core.HolderLookup.Provider registries) {
        return registries.lookupOrThrow(Registries.WORLD_PRESET).getOrThrow(WorldPresets.FLAT).value().createWorldDimensions();
    }

    // ═══════════════════════════════════════════════════════════════════════════════════ input
    /** Real input: a key reaches the game through KeyboardHandler.keyPress (screens, InputEvent.Key, key mappings), a mouse
     *  button through MouseHandler's button callback; where a version's callback cannot be found, the mapping is set directly. */
    static final class Input {
        static final int PRESS = 1, RELEASE = 0;

        static String press(Minecraft mc, KeyMapping km, boolean down) {
            InputConstants.Key key = km.getKey();
            if (key == null || key.equals(InputConstants.UNKNOWN) || key.getValue() < 0) {
                direct(km, down);
                return "unbound: mapping set directly";
            }
            int action = down ? PRESS : RELEASE;
            long win = window(mc);
            try {
                if (key.getType() == InputConstants.Type.MOUSE) {
                    if (mouseButton(mc, win, key.getValue(), action)) return "mouse button " + key.getValue() + " via MouseHandler";
                    staticSet(key, down);
                    return "mouse button " + key.getValue() + " via KeyMapping.set/click (no MouseHandler callback found)";
                }
                boolean scancode = key.getType().name().equals("SCANCODE");   // 26.3 has no SCANCODE type
                int code = scancode ? -1 : key.getValue();
                int scan = scancode ? key.getValue() : 0;
                if (keyboard(mc, win, code, scan, action)) return "key " + key.getName() + " via KeyboardHandler.keyPress";
                staticSet(key, down);
                return "key " + key.getName() + " via KeyMapping.set/click (no KeyboardHandler.keyPress found)";
            } catch (Throwable t) {
                direct(km, down);
                return "mapping set directly (input path threw " + t + ")";
            }
        }

        /** A raw key (no mapping) through the real input path. */
        static String pressKey(Minecraft mc, InputConstants.Key key, boolean down) {
            int action = down ? PRESS : RELEASE;
            long win = window(mc);
            try {
                if (key.getType() == InputConstants.Type.MOUSE) {
                    return mouseButton(mc, win, key.getValue(), action) ? "mouse button " + key.getValue() + " via MouseHandler"
                            : "mouse button " + key.getValue() + ": no MouseHandler callback found";
                }
                return keyboard(mc, win, key.getValue(), 0, action) ? "key " + key.getName() + " via KeyboardHandler.keyPress"
                        : "key " + key.getName() + ": no KeyboardHandler.keyPress found";
            } catch (Throwable t) {
                return "key " + key.getName() + ": input path threw " + t;
            }
        }

        static long window(Minecraft mc) {
            Object w = mc.getWindow();
            for (String n : new String[]{"getWindow", "handle", "getHandle", "window"}) {
                Method m = R.method(w.getClass(), n, 0);
                if (m != null && m.getReturnType() == long.class) {
                    try { return (long) m.invoke(w); } catch (Exception ignored) { }
                }
            }
            return 0L;
        }

        static boolean keyboard(Minecraft mc, long win, int code, int scan, int action) throws Exception {
            Object kh = mc.keyboardHandler;
            for (Method m : R.methods(kh.getClass())) {
                if (!m.getName().equals("keyPress")) continue;
                Class<?>[] p = m.getParameterTypes();
                if (p.length == 5 && p[0] == long.class) { m.invoke(kh, win, code, scan, action, 0); return true; }
                if (p.length == 3 && p[0] == long.class && p[1] == int.class) {
                    m.invoke(kh, win, action, build(p[2], new ArrayDeque<>(List.of((double) code, (double) scan, 0.0)))); return true;
                }
            }
            return false;
        }

        static boolean mouseButton(Minecraft mc, long win, int button, int action) throws Exception {
            Object mh = mc.mouseHandler;
            for (Method m : R.methods(mh.getClass())) {
                if (!m.getName().equals("onPress") && !m.getName().equals("onButton")) continue;
                Class<?>[] p = m.getParameterTypes();
                if (p.length == 4 && p[0] == long.class) { m.invoke(mh, win, button, action, 0); return true; }
                if (p.length == 3 && p[0] == long.class && !p[1].isPrimitive() && p[2] == int.class) {
                    m.invoke(mh, win, build(p[1], new ArrayDeque<>(List.of((double) button, 0.0))), action); return true;
                }
            }
            return false;
        }

        static void staticSet(InputConstants.Key key, boolean down) throws Exception {
            Method set = null, click = null;
            for (Method m : KeyMapping.class.getDeclaredMethods()) {
                if (!Modifier.isStatic(m.getModifiers())) continue;
                Class<?>[] p = m.getParameterTypes();
                if (m.getName().equals("set") && p.length == 2 && p[0] == InputConstants.Key.class) set = m;
                if (m.getName().equals("click") && p.length == 1 && p[0] == InputConstants.Key.class) click = m;
            }
            if (set == null || click == null) throw new IllegalStateException("no KeyMapping.set/click");
            set.setAccessible(true);
            click.setAccessible(true);
            set.invoke(null, key, down);
            if (down) click.invoke(null, key);
        }

        static void direct(KeyMapping km, boolean down) {
            km.setDown(down);
            if (down) {
                Field f = R.field(KeyMapping.class, "clickCount");
                try { if (f != null) f.setInt(km, f.getInt(km) + 1); } catch (Exception ignored) { }
            }
        }

        /** The left mouse button's number on THIS version, read from the game: 0 under GLFW (1.21.x .. 26.2), 1 under
         *  26.3's SDL3, whose AbstractWidget.isValidClickButton accepts only button() == 1 -- a hard-coded 0 makes every
         *  vanilla widget drop the click silently. Read at run time, so no other version's constant is ever inlined. */
        static int leftButton() {
            try {
                return InputConstants.class.getField("MOUSE_BUTTON_LEFT").getInt(null);
            } catch (Exception e) {
                return 0;
            }
        }

        /** A click on a screen at (x, y) GUI coordinates through its mouseClicked/mouseReleased, whatever their shape,
         *  with this version's left mouse button. */
        static String clickScreen(Screen screen, double x, double y) throws Exception {
            int left = leftButton();
            for (String n : new String[]{"mouseClicked", "mouseReleased"}) {
                Method use = null;
                for (Method m : screen.getClass().getMethods()) {
                    if (!m.getName().equals(n)) continue;
                    Class<?>[] p = m.getParameterTypes();
                    if (p.length == 3 && p[0] == double.class) use = m;
                    else if (use == null && p.length >= 1 && !p[0].isPrimitive()) use = m;
                }
                if (use == null) throw new IllegalStateException("no " + n + " on " + screen.getClass().getSimpleName());
                Class<?>[] p = use.getParameterTypes();
                if (p.length == 3 && p[0] == double.class) use.invoke(screen, x, y, left);
                else {
                    Object[] args = new Object[p.length];
                    args[0] = build(p[0], new ArrayDeque<>(List.of(x, y, (double) left, 0.0)));   // x, y, button, modifiers
                    for (int i = 1; i < p.length; i++) args[i] = R.defaultValue(p[i]);
                    use.invoke(screen, args);
                }
            }
            return "mouseClicked + mouseReleased, button " + left;
        }

        /** Build a value of type t (a record/value class of numbers, possibly nested) from the numbers in order. */
        static Object build(Class<?> t, Deque<Double> vals) throws Exception {
            if (t == double.class) return vals.isEmpty() ? 0.0 : vals.poll();
            if (t == float.class) return (float) (vals.isEmpty() ? 0.0 : vals.poll());
            if (t == int.class) return (int) (vals.isEmpty() ? 0.0 : vals.poll());
            if (t == long.class) return (long) (vals.isEmpty() ? 0.0 : vals.poll());
            if (t == boolean.class) return false;
            Constructor<?> best = null;
            for (Constructor<?> c : t.getDeclaredConstructors()) {
                boolean ok = true;
                for (Class<?> p : c.getParameterTypes()) if (!p.isPrimitive() && p.getName().startsWith("java.")) ok = false;
                if (ok && (best == null || c.getParameterCount() > best.getParameterCount())) best = c;
            }
            if (best == null) throw new IllegalStateException("cannot build " + t.getName());
            best.setAccessible(true);
            Object[] args = new Object[best.getParameterCount()];
            Class<?>[] p = best.getParameterTypes();
            for (int i = 0; i < p.length; i++) args[i] = build(p[i], vals);
            return best.newInstance(args);
        }
    }

    // ═══════════════════════════════════════════════════════════════════════════════════ reflection
    static Object enumValue(Class<?> e, String name) {
        for (Object c : e.getEnumConstants()) if (((Enum<?>) c).name().equals(name)) return c;
        return null;
    }

    static String nearest(String want, List<String> names) {
        List<String> sorted = new ArrayList<>(names);
        sorted.sort((a, b) -> Integer.compare(dist(want, a), dist(want, b)));
        return String.join(", ", sorted.subList(0, Math.min(6, sorted.size())));
    }

    static int dist(String a, String b) {
        int[] prev = new int[b.length() + 1], cur = new int[b.length() + 1];
        for (int j = 0; j <= b.length(); j++) prev[j] = j;
        for (int i = 1; i <= a.length(); i++) {
            cur[0] = i;
            for (int j = 1; j <= b.length(); j++) {
                cur[j] = Math.min(Math.min(cur[j - 1] + 1, prev[j] + 1), prev[j - 1] + (a.charAt(i - 1) == b.charAt(j - 1) ? 0 : 1));
            }
            int[] t = prev; prev = cur; cur = t;
        }
        return prev[b.length()] - (b.contains(a) || a.contains(b) ? 100 : 0);
    }

    /** Reflection on Mojang's names, which NeoForge runs with (and 26.x ships). */
    static final class R {
        private static final Map<String, Object> FOUND = new LinkedHashMap<>();

        static List<Field> fields(Class<?> c) {
            List<Field> out = new ArrayList<>();
            for (Class<?> k = c; k != null && k != Object.class; k = k.getSuperclass()) {
                for (Field f : k.getDeclaredFields()) {
                    if (Modifier.isStatic(f.getModifiers())) continue;
                    try { f.setAccessible(true); } catch (Throwable t) { continue; }
                    out.add(f);
                }
            }
            return out;
        }

        static Field field(Class<?> c, String name) {
            for (Class<?> k = c; k != null && k != Object.class; k = k.getSuperclass()) {
                try {
                    Field f = k.getDeclaredField(name);
                    f.setAccessible(true);
                    return f;
                } catch (NoSuchFieldException ignored) {
                } catch (Throwable t) {
                    return null;
                }
            }
            return null;
        }

        static Object get(Object o, String name) {
            if (o == null) return null;
            Field f = field(o.getClass(), name);
            try { return f == null ? null : f.get(o); } catch (Exception e) { return null; }
        }

        static List<Method> methods(Class<?> c) {
            List<Method> out = new ArrayList<>();
            for (Class<?> k = c; k != null && k != Object.class; k = k.getSuperclass()) {
                for (Method m : k.getDeclaredMethods()) {
                    try { m.setAccessible(true); } catch (Throwable t) { continue; }
                    out.add(m);
                }
            }
            for (Method m : c.getMethods()) if (!out.contains(m)) out.add(m);
            return out;
        }

        static Method method(Class<?> c, String name, int params) {
            for (Method m : methods(c)) if (m.getName().equals(name) && m.getParameterCount() == params) return m;
            return null;
        }

        /** o.name(args) for the first method of that name and arity whose parameters accept the args; null if none / it threw. */
        static Object call(Object o, String name, Object... args) {
            if (o == null) return null;
            for (Method m : methods(o.getClass())) {
                if (!m.getName().equals(name) || m.getParameterCount() != args.length) continue;
                Class<?>[] p = m.getParameterTypes();
                boolean ok = true;
                for (int i = 0; i < p.length; i++) {
                    if (args[i] != null && !box(p[i]).isInstance(args[i])) ok = false;
                }
                if (!ok) continue;
                try { return m.invoke(o, args); } catch (Exception e) { return null; }
            }
            return null;
        }

        static Class<?> box(Class<?> p) {
            if (!p.isPrimitive()) return p;
            if (p == int.class) return Integer.class;
            if (p == long.class) return Long.class;
            if (p == double.class) return Double.class;
            if (p == float.class) return Float.class;
            if (p == boolean.class) return Boolean.class;
            if (p == short.class) return Short.class;
            if (p == byte.class) return Byte.class;
            return Character.class;
        }

        static Object defaultValue(Class<?> t) {
            if (t == boolean.class) return false;
            if (t == int.class) return 0;
            if (t == long.class) return 0L;
            if (t == double.class) return 0.0;
            if (t == float.class) return 0f;
            if (t == short.class) return (short) 0;
            if (t == byte.class) return (byte) 0;
            if (t == char.class) return (char) 0;
            return null;
        }

        static Object objectMethod(Object proxy, Method m, Object[] args, String name) {
            return switch (m.getName()) {
                case "equals" -> proxy == args[0];
                case "hashCode" -> System.identityHashCode(proxy);
                default -> name;
            };
        }

        /** The Component a GUI entry carries: its no-argument method returning one (GuiMessage.content(), Subtitle.getText()). */
        static Component componentOf(Object o) {
            if (o == null) return null;
            if (o instanceof Component c) return c;
            for (String n : new String[]{"content", "getText", "text", "getMessage"}) {
                Method m = method(o.getClass(), n, 0);
                if (m != null && Component.class.isAssignableFrom(m.getReturnType())) {
                    try { return (Component) m.invoke(o); } catch (Exception ignored) { }
                }
            }
            for (Method m : methods(o.getClass())) {
                if (m.getParameterCount() == 0 && Component.class.isAssignableFrom(m.getReturnType())) {
                    try { return (Component) m.invoke(o); } catch (Exception ignored) { }
                }
            }
            for (Field f : fields(o.getClass())) {
                if (Component.class.isAssignableFrom(f.getType())) {
                    try { return (Component) f.get(o); } catch (Exception ignored) { }
                }
            }
            return null;
        }

        /** The first object reachable from root through the game's own fields (3 levels) that passes the test; cached by key. */
        static Object reachable(Object root, java.util.function.Predicate<Object> test, String key) {
            Object hit = FOUND.get(key);
            if (hit != null) return hit;
            Map<Object, Boolean> seen = new IdentityHashMap<>();
            List<Object> level = new ArrayList<>(List.of(root));
            for (int depth = 0; depth <= 3 && !level.isEmpty(); depth++) {
                List<Object> next = new ArrayList<>();
                for (Object o : level) {
                    if (seen.put(o, Boolean.TRUE) != null) continue;
                    try {
                        if (test.test(o)) { FOUND.put(key, o); return o; }
                    } catch (Throwable ignored) {
                    }
                    for (Field f : fields(o.getClass())) {
                        if (f.getType().isPrimitive()) continue;
                        Object v;
                        try { v = f.get(o); } catch (Throwable t) { continue; }
                        if (v == null) continue;
                        String cn = v.getClass().getName();
                        if (cn.startsWith("net.minecraft.") || cn.startsWith("com.mojang.")) next.add(v);
                    }
                }
                level = next;
            }
            return null;
        }
    }
}
