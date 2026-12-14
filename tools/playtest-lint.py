#!/usr/bin/env python3
"""Check a .playtest script without Minecraft: the grammar the Gate C carrier's playtest mode runs
(templates/smoke-harness/.../PlaytestRunner.java, -Dsmokeharness.testmode=playtest -Dsmokeharness.playtest=<file>).

    python3 tools/playtest-lint.py FILE [FILE ...]    one line per problem (FILE:LINE: message); exit 1 on any
    python3 tools/playtest-lint.py --self-check

The grammar (one line at a time; blank lines and '# comments' are ignored):
    <command>                      a Minecraft command, run as the player (a leading '/' is accepted); fails the step on failure;
                                   a 1.21 gamerule name (randomTickSpeed) the server refuses is retried under its 26.x id
                                   (minecraft:random_tick_speed; the runner's RENAMED_GAMERULES), and a 1.21 name that
                                   table lacks is a lint problem (it fails on 26.x)
    @assert <command>              the command must succeed (e.g. execute if entity @e[type=...])
    @intent <text>                 the script's intent (in the header) or the step's (inside a step)
    @step <name>                   starts a step; lines before the first @step form step "main"
    @wait <N>t | <N>s              ticks or seconds (a second is 20 ticks)
    @aim entity <type id | selector> [if-present] | @aim pos <x> <y> <z> (~ relative) | @aim look <yaw> <pitch>
                                   (if-present: no such entity passes -- a repeated strike after the kill)
    (before any input line -- @key, @click, @type, @aim, @fight, @mine -- the runner waits up to 60s while a vanilla loading
     screen is up, so an input is never lost to the level still loading)
    @key <mapping name> [hold <duration>]   a key mapping by name (key.attack, key.hotbar.1, a mod's own), or a raw
                                   key by its name (key.keyboard.escape, key.mouse.left); default hold 2t
    @click slot <N> | @click button "<text>" | @click item "<name>"   (item: the open menu's slot whose item's name
                                   contains the text, case-insensitive: no slot numbers when a page's size moves its tiles;
                                   a button's or an item's text may be /regex/, the first that matches is clicked, so a
                                   script can take whichever of several choices a page offers: /Use my Claude|Use API keys/)
                                   a slot or item click may end in `right` (the right mouse button: carrying a stack it
                                   puts ONE down, on a stack it picks up half) or `shift` (a shift-click: the stack moves)
    @type "<text>"                 the open screen's text box (the focused one, else the first) is set to the text
    @expect <kind> [<match>] [gone] [within <duration>]   kinds: sound subtitle chat title actionbar bossbar screen error;
                                   match = case-insensitive substring of the text or of a translation key, or /regex/;
                                   chat counts from the step's start (the first step's: from the join)
    @expect command <command> [within <duration>]   wait until the command succeeds: it is sent again as soon as the
                                   server answers the last try (about once a tick); PASS at the first success, FAIL at
                                   the time limit (default 10s) naming the command and what its last try said. Use it
                                   wherever a fixed @wait would give the world time to catch up before an @assert
    @shot <name>                   a screenshot <out>/<NN>-<name>.png
                                   (a name starting `hero` -- `@shot hero-boss-down` -- is the playtest's hero
                                   shot: promotion-review.py pins it above the rest)
    @goto structure <id | #tag> [in <dimension>]   travel to the nearest naturally generated one (/locate), inside its start piece
    @fight <selector | UUID> within <duration> [inside <x0> <z0> <x1> <z1>]   (block columns; ~ relative to him at
                                   the start; within at least 1s) beat every entity it matches with what is in his hand:
                                   nearest first, walking up to reach, swinging at full charge, a jump and a step aside when
                                   walking makes no headway; with a box he does not walk out of it, and walks back in if a
                                   hit knocks him out. Who is left is the server's answer. PASS when every one is beaten;
                                   FAIL at the time limit naming each one left, or when it matches nothing alive at all
    @mine pos <x> <y> <z> within <duration>   (~ relative to him; the block that holds that point) break one block the
                                   way a player does: every tick he looks at its centre and the attack key stays held, so
                                   the game mines it at the speed of what is in his hand; no fixed hold. PASS when the
                                   server says it is air; FAIL at the time limit (from the first swing) naming the block,
                                   the crosshair, his hand and game mode, and at once when it is already air or out of reach
    @repeat <N> [until <command>] ... @end-repeat   the block's lines up to N times, stopping when the command succeeds
    @repeat each <selector> max <N> [until <command>] ... @end-repeat
                                   the block for every entity the selector matched when it began, up to N times each
                                   (N is required: a condition never met FAILs after N runs, naming N);
                                   {it} in its lines (commands, @aim entity, until) is that entity's UUID
    @allow error <regex>           ERROR log lines matching it do not fail a step (header: the whole run; in a step: that step)
    @world [flat|normal] [structures] [seed=<n>]   header only: the fresh world (default flat, seed 0;
                                   structures: the flat world's villages and strongholds, off by default)
    @continue-on-fail              header only: run the next step after a failed one
    @end                           stop reading here
A warning (said, never a failure): an @assert right after a fixed @wait that follows an @expect chat|actionbar|title
races the world (the @wait guesses how long the world takes to follow what was seen); it suggests `@expect command`.
A comment line `# playtest-lint: allow <reason>` just above the @assert silences it (a comment never ends a line: a
`#` after a command is part of the command).
Standard library only.
"""
import pathlib, re, sys

KINDS = ("sound", "subtitle", "chat", "title", "actionbar", "bossbar", "screen", "error")
DIRECTIVES = ("@intent", "@step", "@assert", "@wait", "@aim", "@key", "@click", "@type", "@expect", "@shot", "@fight", "@mine", "@goto", "@repeat",
              "@end-repeat", "@allow",
              "@world", "@continue-on-fail", "@end")
DURATION = re.compile(r"\d+(?:\.\d+)?[ts]")
NUM = re.compile(r"-?\d+(?:\.\d+)?")
UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|\{it\}")   # {it}: @repeat each


RUNNER = pathlib.Path(__file__).resolve().parent.parent / \
    "templates/smoke-harness/src/main/java/com/forgeupgrade/smokeharness/PlaytestRunner.java"
_RENAMED = []


def renamed_gamerules():
    """{1.21 gamerule name: its 1.21.11/26.x id}: the runner's own RENAMED_GAMERULES (PlaytestRunner.java), so the linter
    and the runner never disagree. A command naming a 1.21 rule is retried under its new id when the server refuses."""
    if not _RENAMED:
        text = RUNNER.read_text(encoding="utf-8") if RUNNER.is_file() else ""
        _RENAMED.append(dict(re.findall(r'Map\.entry\("(\w+)", "(\w+)"\)', text.split("RENAMED_GAMERULES", 1)[-1]
                                       .split(";", 1)[0])))
    return _RENAMED[0]


def gamerule_problem(cmd):
    """A WARNING (never blocks a run: it is fine on 1.21.x, and a mod's own rule may be camelCase) for a gamerule a
    script sets that may not run on 26.x: a camelCase name the runner has no 26.x id for (26.x refuses every 1.21
    vanilla camelCase name: `Incorrect argument for command`, #396), or None."""
    m = re.match(r"/?gamerule\s+([A-Za-z_:]+)", cmd)
    if not m or not re.fullmatch(r"[a-z]+[A-Z]\w*", m.group(1)) or m.group(1) in renamed_gamerules():
        return None
    return (f"warning: gamerule {m.group(1)}: not a 1.21 vanilla rule the runner can retry under a 26.x id "
            f"(RENAMED_GAMERULES in PlaytestRunner.java), so on 26.x this line fails if 26.x refuses the name; fine on "
            f"1.21.x, and for a mod's own rule; for a vanilla rule 26.x replaced (doFireTick), use another way on 26.x")


def _coord(s):
    return bool(NUM.fullmatch(s[1:]) if s.startswith("~") and len(s) > 1 else s == "~" or NUM.fullmatch(s))


def _regex(s):
    try:
        re.compile(s)
        return None
    except re.error as e:
        return str(e)


ALLOW = re.compile(r"#\s*playtest-lint:\s*allow\b(.*)$")
RACE_KINDS = ("chat", "actionbar", "title")


def race_warnings(lines):
    """[(line, warning)] for an @assert right after a fixed @wait that follows an @expect chat|actionbar|title: the
    observation says something HAPPENED, the wait guesses how long the world takes to follow, and on a slow tick the
    assert runs first (a different step fails on each run while the mod is correct). `@expect command` waits exactly
    as long as it takes. A comment line `# playtest-lint: allow <reason>` just above the @assert silences it."""
    out, chain, allow = [], [], None
    for no, raw in enumerate(lines, 1):
        t = raw.strip()
        if not t:
            continue
        if t.startswith("#"):
            m = ALLOW.match(t)
            if m:
                allow = m.group(1).strip()
            continue
        d, _, arg = t.partition(" ")
        d, arg = d.lower(), arg.strip()
        if not t.startswith("@"):
            d = ""
        if d == "@end":
            break
        if d == "@step":
            chain, allow = [], None
            continue
        race = d == "@assert" and len(chain) >= 2 and chain[-1][1] == "@wait" and chain[-2][1] == "@expect" \
            and chain[-2][2].split(" ", 1)[0].lower() in RACE_KINDS
        if race and allow is None:
            wait, kind = chain[-1][2], chain[-2][2].split(" ", 1)[0].lower()
            secs = float(wait[:-1]) / (20 if wait.endswith("t") else 1) if DURATION.fullmatch(wait) else 0
            out.append((no, f"warning: @assert right after a fixed `@wait {wait}` that follows `@expect {kind}` (line "
                            f"{chain[-2][0]}): on a slow tick the world has not caught up when the wait ends, and the "
                            f"step fails at random; wait for it instead: `@expect command {arg.lstrip('/')} within "
                            f"{max(10, int(secs + 0.999))}s` (or, when the fixed wait is the point, a comment line "
                            f"`# playtest-lint: allow <reason>` just above)"))
        elif race and not allow:
            out.append((no, "warning: `# playtest-lint: allow` needs a reason, so it silences nothing: "
                            "`# playtest-lint: allow <why the fixed wait is right here>`"))
        chain.append((no, d, arg))
        chain = chain[-2:]
        allow = None
    return out


def lint(text):
    """-> (problems [(line, message)], summary {steps, lines, header}) for a script's text."""
    probs, steps, in_step, n = [], [], False, 0
    block = None                    # the line of the @repeat that is open, if any
    lines = text.splitlines()
    if lines and lines[0].startswith("﻿"):
        lines[0] = lines[0][1:]
    for no, raw in enumerate(lines, 1):
        t = raw.strip()
        if not t or t.startswith("#"):
            continue
        if not t.startswith("@"):
            if not in_step:
                steps.append("main"); in_step = True
            if t in ("/", ""):
                probs.append((no, "an empty command"))
            g = gamerule_problem(t)
            if g:
                probs.append((no, g))
            n += 1
            continue
        d, _, arg = t.partition(" ")
        d, arg = d.lower(), arg.strip()
        if d not in DIRECTIVES:
            probs.append((no, f"unknown directive {d} (known: {' '.join(DIRECTIVES)})")); continue
        if d == "@end":
            if block:
                probs.append((block, "@repeat without @end-repeat (the script ends inside it)"))
            break
        if block and d in ("@repeat", "@step", "@world", "@continue-on-fail", "@intent", "@allow"):
            probs.append((no, f"{d} cannot be inside an @repeat block (close it with @end-repeat first)")); continue
        if d == "@end-repeat":
            if not block:
                probs.append((no, "@end-repeat without @repeat"))
            block = None
            continue
        if d == "@repeat":
            if not in_step:
                steps.append("main"); in_step = True
            m = re.fullmatch(r"(?:(\d+)|each\s+(\S+)\s+max\s+(\d+))(?:\s+until\s+(.+))?", arg)
            if not m:
                probs.append((no, "@repeat <N> [until <command>] | @repeat each <selector> max <N> [until <command>]"
                                  " (every block needs its bound N)"))
            else:
                n_ = int(m.group(1) or m.group(3) or 1)
                if not 1 <= n_ <= 1000:
                    probs.append((no, "@repeat: N is 1-1000"))
                elif m.group(1) and not m.group(4) and n_ < 2:
                    probs.append((no, f"@repeat {n_} does nothing a block would not"))
            block = no
            continue
        if d in ("@world", "@continue-on-fail"):
            if in_step:
                probs.append((no, f"{d} belongs in the header, before the first step"))
            if d == "@world":
                for w in arg.split():
                    if w not in ("flat", "normal", "default", "structures") and not re.fullmatch(r"seed=-?\d+", w):
                        probs.append((no, f"@world takes flat|normal, structures and seed=<n>, not {w!r}"))
            continue
        if d == "@intent":
            continue
        if d == "@step":
            if not arg:
                probs.append((no, "@step needs a name"))
            steps.append(arg); in_step = True; continue
        if d == "@allow":
            k, _, rx = arg.partition(" ")
            if k != "error" or not rx.strip():
                probs.append((no, "@allow error <regex>"))
            elif _regex(rx.strip()):
                probs.append((no, f"@allow error: bad regex: {_regex(rx.strip())}"))
            continue
        if not in_step:
            steps.append("main"); in_step = True
        n += 1
        a = arg.split()
        if d == "@assert":
            if not arg:
                probs.append((no, "@assert needs a command"))
        elif d == "@wait":
            if not DURATION.fullmatch(arg):
                probs.append((no, f"a duration is <N>t (ticks) or <N>s (seconds), not {arg!r}"))
        elif d == "@aim":
            how = a[0] if a else ""
            if how == "entity":
                if len(a) < 2:
                    probs.append((no, "@aim entity <type id or selector>"))
            elif how == "pos":
                if len(a) != 4 or not all(_coord(x) for x in a[1:]):
                    probs.append((no, "@aim pos <x> <y> <z> (numbers, ~ relative)"))
            elif how == "look":
                if len(a) != 3 or not all(NUM.fullmatch(x) for x in a[1:]):
                    probs.append((no, "@aim look <yaw> <pitch>"))
            else:
                probs.append((no, f"@aim entity|pos|look, not {how!r}"))
        elif d == "@key":
            if not (len(a) == 1 or (len(a) == 3 and a[1] == "hold" and DURATION.fullmatch(a[2]))):
                probs.append((no, "@key <key.mapping.name> [hold <duration>]"))
        elif d == "@click":
            k, _, rest = arg.partition(" ")
            rest = rest.strip()
            if k in ("slot", "item"):
                rest = re.sub(r"\s+(right|shift)$", "", rest)
            if not ((k == "slot" and re.fullmatch(r"\d+", rest)) or (k in ("button", "item") and rest)):
                probs.append((no, '@click slot <N> [right|shift] | @click button "<text>" | @click item "<name>" [right|shift]'))
            elif k in ("button", "item") and len(rest) >= 2 and rest.startswith("/") and rest.endswith("/"):
                bad = _regex(rest[1:-1])
                if bad:
                    probs.append((no, f"@click {k}: bad regex: {bad}"))
        elif d == "@type":
            if not arg.strip().strip('"'):
                probs.append((no, '@type "<text>"'))
        elif d == "@expect" and a and a[0].lower() == "command":
            rest = a[1:]
            if len(rest) >= 2 and rest[-2] == "within":
                if not DURATION.fullmatch(rest[-1]):
                    probs.append((no, f"within takes a duration (<N>t or <N>s), not {rest[-1]!r}"))
                rest = rest[:-2]
            if not " ".join(rest).lstrip("/").strip():
                probs.append((no, "@expect command <command> [within <duration>]"))
            else:
                g = gamerule_problem(" ".join(rest))
                if g:
                    probs.append((no, g))
        elif d == "@expect":
            if not a or a[0].lower() not in KINDS:
                probs.append((no, f"unknown @expect kind {a[0] if a else ''!r} (kinds: {' '.join(sorted(KINDS))}, and command)")); continue
            kind, rest = a[0].lower(), a[1:]
            if len(rest) >= 2 and rest[-2] == "within":
                if not DURATION.fullmatch(rest[-1]):
                    probs.append((no, f"within takes a duration (<N>t or <N>s), not {rest[-1]!r}"))
                rest = rest[:-2]
            if rest and rest[-1] == "gone":
                rest = rest[:-1]
            match = " ".join(rest)
            if len(match) >= 2 and match[0] == match[-1] == '"':
                match = match[1:-1]
            if not match and kind != "error":
                probs.append((no, f"@expect {kind} needs a match"))
            if len(match) >= 2 and match.startswith("/") and match.endswith("/") and _regex(match[1:-1]):
                probs.append((no, f"@expect: bad /regex/: {_regex(match[1:-1])}"))
        elif d == "@shot":
            if not re.fullmatch(r"[A-Za-z0-9._-]+", arg):
                probs.append((no, "@shot <name> (letters, digits, . _ -)"))
        elif d == "@fight":
            m = re.fullmatch(r"(\S+)\s+within\s+(\S+)(?:\s+inside\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+))?", arg)
            if not m or not (m.group(1).startswith("@") or UUID.fullmatch(m.group(1))):
                probs.append((no, "@fight <selector or UUID> within <duration> [inside <x0> <z0> <x1> <z1>]"))
            elif not DURATION.fullmatch(m.group(2)):
                probs.append((no, "@fight: within takes a duration (<N>t or <N>s)"))
            elif float(m.group(2)[:-1]) * (20 if m.group(2).endswith("s") else 1) < 20:
                probs.append((no, "@fight: within at least 1s"))
            elif m.group(3) and not all(_coord(v) for v in m.group(3, 4, 5, 6)):
                probs.append((no, "@fight inside <x0> <z0> <x1> <z1>: four coordinates (~ relative)"))
            elif m.group(3) and all(NUM.fullmatch(v) for v in m.group(3, 4, 5, 6)) and (
                    float(m.group(3)) > float(m.group(5)) or float(m.group(4)) > float(m.group(6))):
                probs.append((no, "@fight inside <x0> <z0> <x1> <z1>: x0 <= x1 and z0 <= z1"))
        elif d == "@mine":
            m = re.fullmatch(r"pos\s+(\S+)\s+(\S+)\s+(\S+)\s+within\s+(\S+)", arg)
            if not m or not all(_coord(v) for v in m.group(1, 2, 3)):
                probs.append((no, "@mine pos <x> <y> <z> within <duration> (numbers, ~ relative)"))
            elif not DURATION.fullmatch(m.group(4)):
                probs.append((no, "@mine: within takes a duration (<N>t or <N>s)"))
            elif float(m.group(4)[:-1]) * (20 if m.group(4).endswith("s") else 1) < 1:
                probs.append((no, "@mine: within at least 1t"))
        elif d == "@goto":
            if not re.fullmatch(r"structure\s+#?[a-z0-9_.-]+:[a-z0-9_./-]+(\s+in\s+[a-z0-9_.-]+:[a-z0-9_./-]+)?", arg):
                probs.append((no, "@goto structure <id or #tag> [in <dimension>]"))
    if block:
        probs.append((block, "@repeat without @end-repeat"))
    if not steps:
        probs.append((0, "the script has no steps"))
    probs += race_warnings(lines)
    probs.sort(key=lambda x: x[0])
    return probs, {"steps": steps, "lines": n}


def self_check():
    ok = True

    def expect(cond, what):
        nonlocal ok
        if not cond:
            print(f"self-check: FAIL {what}")
            ok = False

    good = "\n".join([
        "# header", "@intent prove it", "@world flat structures seed=3", "@continue-on-fail", "@allow error Narrator",
        "@step one", "/say hi", "@expect chat hi within 5s", "@wait 10t", "@wait 1.5s",
        "@aim entity minecraft:zombie", "@aim entity @e[type=zombie,limit=1]", "@aim entity minecraft:zombie if-present", "@goto structure #minecraft:village", "@goto structure minecraft:fortress in minecraft:the_nether",
        "@repeat each @e[tag=t] max 5 until execute unless entity {it}", "@aim entity {it}", "@fight {it} within 20s", "@end-repeat", "@aim pos ~ ~1 10", "@aim look 90 -10",
        "@key key.attack", "@key key.forward hold 20t", "@click slot 36", "@click slot 1 right", "@click slot 0 shift", '@click button "Done"', '@click item "Done"', '@click item "Oak Planks" shift', '@click item /Use my Claude|Use API keys/', '@click button /^Done$/', '@type "a red apple"',
        "@expect sound entity.zombie.* gone within 2s", "@expect subtitle /zombie (hurts|groans)/", "@expect error gone",
        "@expect screen none", "@expect command execute if entity @e[tag=t] within 5s", "@expect command /say ok", "@fight @e[tag=wave] within 60s", "@fight @e[type=zombie] within 30s inside -15 -15 15 15", "@fight @e[tag=w] within 30s inside ~-10 ~-10 ~10 ~10", "@mine pos ~ ~1 ~2 within 10s", "@mine pos 10 -60 3.5 within 40t", "@shot after-fight", "@assert execute if entity @s", "@step two", "@allow error Foo.*", "@end",
        "@not-a-directive after end is ignored"])
    p, s = lint(good)
    expect(p == [] and s["steps"] == ["one", "two"] and s["lines"] == 37, f"a script using every directive is clean: {p} {s}")
    for src, want in [("@step a\n@repeat each @e[tag=t] until execute unless entity {it}\n@wait 1t\n@end-repeat", "bound N"),
                      ("@step a\n@repeat until execute if entity @s\n@wait 1t\n@end-repeat", "bound N"),
                      ("@step a\n@repeat 3\n@wait 1t", "without @end-repeat"), ("@step a\n@end-repeat", "without @repeat"),
                      ("@step a\n@repeat 3\n@step b\n@end-repeat", "cannot be inside"),
]:
        expect(any(want in m for _n, m in lint(src)[0]), f"{src!r} is refused naming {want!r}: {lint(src)[0]}")
    for bad, want in (("@step a\n@wait 10", "a duration"), ("@step a\n@expect smell roses", "unknown @expect kind"),
                      ("@step a\n@aim at zombie", "@aim entity|pos|look"), ("@step a\n@key key.use hold", "@key <key"),
                      ("@step a\n@click 3", "@click slot"), ("@step a\n@click slot 3 middle", "@click slot"), ("@step a\n@type", "@type"), ("@step a\n@world flat", "header"),
                      ("@step a\n@expect chat", "needs a match"), ("@step a\n@click item /(/", "bad regex"), ("@step a\n@expect chat /(/", "bad /regex/"),
                      ("@step a\n@shot bad name", "@shot <name>"), ("@step a\n@frobnicate", "unknown directive"),
                      ("@world tilted", "@world takes"), ("# nothing", "no steps"), ("@step a\n@allow warn x", "@allow error"),
                      ("@step a\n@expect title x within soon", "within takes a duration"),
                      ("@step a\n@expect command", "@expect command <command>"),
                      ("@step a\n@expect command within 5s", "@expect command <command>"),
                      ("@step a\n@expect command execute if entity @s within soon", "within takes a duration"),
                      ("@step a\n@fight zombie within 30s", "@fight <selector or UUID>"), ("@step a\n@fight @e within soon", "within takes a duration"),
                      ("@step a\n@fight @e within 30s inside 5 5 -5 -5", "x0 <= x1"),
                      ("@step a\n@fight @e within 10t", "at least 1s"),
                      ("@step a\n@mine ~ ~ ~ within 5s", "@mine pos"), ("@step a\n@mine pos ~ ~ within 5s", "@mine pos"),
                      ("@step a\n@mine pos a b c within 5s", "@mine pos"), ("@step a\n@mine pos 1 2 3", "@mine pos"),
                      ("@step a\n@mine pos 1 2 3 within soon", "@mine: within takes a duration"), ("@step a\n@mine pos 1 2 3 within 0s", "at least 1t")):
        p, _ = lint(bad)
        expect(any(want in m for _, m in p), f"{bad!r} -> a problem containing {want!r}: {p}")
    # #396: a 1.21 gamerule name runs on 26.x only through the runner's table; one it lacks is refused here
    rn = renamed_gamerules()
    expect(rn.get("randomTickSpeed") == "random_tick_speed" and rn.get("doImmediateRespawn") == "immediate_respawn"
           and rn.get("disableRaids") == "raids" and len(rn) >= 50, f"the runner's gamerule table is read: {len(rn)}")
    p, _ = lint("@step a\ngamerule randomTickSpeed 400\n/gamerule doDaylightCycle false\ngamerule minecraft:random_tick_speed 3")
    expect(p == [], f"gamerules the runner maps, and a 26.x id, are clean: {p}")
    p, _ = lint("@step a\ngamerule doFireTick false")
    expect(len(p) == 1 and p[0][1].startswith("warning: gamerule doFireTick") and p[0][0] == 2,
           f"a gamerule with no 26.x id is a warning on its line: {p}")
    # #426: an @assert right after a fixed @wait that follows @expect chat|actionbar|title races the world
    race = "@step a\nsay go\n@expect chat go within 5s\n# a comment\n\n@wait 2s\n@assert execute if entity @s"
    p, _ = lint(race)
    expect(len(p) == 1 and p[0][0] == 7 and p[0][1].startswith("warning: @assert right after a fixed `@wait 2s`")
           and "@expect command execute if entity @s within 10s" in p[0][1] and "(line 3)" in p[0][1],
           f"the wait-then-assert race is a warning on the @assert, suggesting @expect command: {p}")
    p, _ = lint(race.replace("@wait 2s", "@wait 300t").replace("@expect chat", "@expect actionbar"))
    expect(len(p) == 1 and "within 15s" in p[0][1], f"the suggested limit covers a longer wait: {p}")
    p, _ = lint(race.replace("@assert", "# playtest-lint: allow the mod's timer is fixed at 2s\n@assert"))
    expect(p == [], f"a `# playtest-lint: allow <reason>` line above silences it: {p}")
    p, _ = lint(race.replace("@assert", "# playtest-lint: allow\n@assert"))
    expect(len(p) == 1 and "needs a reason" in p[0][1], f"an allow with no reason silences nothing: {p}")
    for ok_src in (race.replace("@expect chat", "@expect sound"), race.replace("@wait 2s", "say between\n@wait 2s"),
                   race.replace("@wait 2s", "@wait 2s\n@step b"),
                   race.replace("@wait 2s\n@assert execute if entity @s", "@expect command execute if entity @s within 5s")):
        expect(lint(ok_src)[0] == [], f"no race warning for {ok_src!r}: {lint(ok_src)[0]}")
    p, s = lint("say hi\n@expect chat hi")
    expect(p == [] and s["steps"] == ["main"], "lines before any @step form step 'main'")
    p, _ = lint("@step a\n@wait 5x")
    expect(p and p[0][0] == 2, "a problem names its line")
    fixtures = sorted((pathlib.Path(__file__).resolve().parent.parent / "templates/gatec-carrier/playtests").glob("*.playtest"))
    expect(len(fixtures) >= 2, f"the carrier's fixtures are present: {fixtures}")
    for f in fixtures:
        p, _ = lint(f.read_text(encoding="utf-8"))
        expect(p == [], f"{f.name} lints clean: {p}")
    print("self-check:", "OK" if ok else "FAIL")
    return 0 if ok else 1


def main(argv):
    if "--self-check" in argv:
        return self_check()
    files = [a for a in argv if not a.startswith("-")]
    if not files:
        print(__doc__.strip().splitlines()[0]); print("usage: playtest-lint.py FILE [FILE ...] | --self-check")
        return 2
    bad = 0
    for f in files:
        p = pathlib.Path(f)
        try:
            text = p.read_text(encoding="utf-8")
        except OSError as e:
            print(f"{f}: cannot read: {e}"); bad += 1; continue
        probs, s = lint(text)
        for no, m in probs:
            print(f"{p.as_posix()}:{no}: {m}")
        probs = [x for x in probs if not x[1].startswith("warning:")]       # a warning is said, never a failure
        bad += bool(probs)
        if not probs:
            print(f"{p.as_posix()}: OK ({len(s['steps'])} step(s), {s['lines']} line(s))")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
