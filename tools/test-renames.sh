#!/usr/bin/env bash
# Prove the rename-table generators and composer do what the table needs, on synthetic inputs, so
# the test needs no Minecraft jar and publishes none.
set -uo pipefail
cd "$(dirname "$0")/.."
. tools/python.sh || exit 1   # python3 on Windows too
ROOT="$PWD"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
pass=0; fail=0
ok()  { echo "  PASS  $1"; pass=$((pass+1)); }
bad() { echo "  FAIL  $1"; fail=$((fail+1)); }

echo "1. compose-renames.py"
printf '# header\n#!exhaustive  # inherited\n#             # block comment\nre:foo\tbar\na.b.Hand\ta.c.Hand\n\n#!strict  # own rows\n' > "$T/hand.tsv"
printf 'a.b.Hand\tWRONG.Hand\nx.y.Moved\tx.z.Moved\n' > "$T/gen.tsv"
python3 tools/compose-renames.py --hand "$T/hand.tsv" --generated "$T/gen.tsv" --generated "$T/absent.tsv" --out "$T/out.tsv" >"$T/log" 2>&1
code=$?
[ $code = 0 ] && ok "a missing generated map is reported and skipped (exit 0)" || bad "compose exit $code"
grep -q 'absent.tsv not found' "$T/log" && ok "the missing map is named" || bad "missing map not reported"
grep -q $'^a.b.Hand\ta.c.Hand$' "$T/out.tsv" && ! grep -q 'WRONG' "$T/out.tsv" && ok "a hand row beats a generated row with the same key" \
  || bad "generated row overrode or duplicated a hand row"
python3 - "$T/out.tsv" <<'PY' && ok "generated rows land INSIDE the #!exhaustive block, before #!strict" || bad "generated rows outside the exhaustive block"
import sys
L=open(sys.argv[1]).read().split('\n')
ex=next(i for i,l in enumerate(L) if l.startswith('#!exhaustive')); st=next(i for i,l in enumerate(L) if l.startswith('#!strict'))
mv=L.index('x.y.Moved\tx.z.Moved'); sys.exit(0 if ex < mv < st and L[ex+1].startswith('#  ') else 1)
PY
printf 're:a\tb\n' > "$T/nomarker.tsv"
python3 tools/compose-renames.py --hand "$T/nomarker.tsv" --out "$T/x.tsv" >/dev/null 2>&1
[ $? = 2 ] && ok "a hand table without #!exhaustive is refused (exit 2)" || bad "missing marker not refused"

echo "2. gen-color-renames.py: the rule"
python3 - "$ROOT" <<'PY'
import importlib.util, sys
s = importlib.util.spec_from_file_location("g", sys.argv[1] + "/tools/gen-color-renames.py")
g = importlib.util.module_from_spec(s); s.loader.exec_module(g)
C = g.COLLECTION
old = {"Blocks": {"WHITE_WOOL": "B", "LIGHT_BLUE_WOOL": "B", "BLUE_WOOL": "B", "WHITE_TERRACOTTA": "B",
                  "WHITE_STILL_HERE": "B", "WHITE_BOTH": "B", "STONE": "B"}}
new = {"Blocks": {"WOOL": C, "DYED_TERRACOTTA": C, "WHITE_STILL_HERE": "B", "BOTH": C, "DYED_BOTH": C, "STONE": "B"}}
rows, refused = g.generate(old, new, ["white", "lightBlue", "blue"])
r = dict(rows)
checks = {
  "plain family": r.get("Blocks.WHITE_WOOL") == "Blocks.WOOL.white()",
  "LIGHT_BLUE is not read as BLUE": r.get("Blocks.LIGHT_BLUE_WOOL") == "Blocks.WOOL.lightBlue()",
  "DYED_ prefix family": r.get("Blocks.WHITE_TERRACOTTA") == "Blocks.DYED_TERRACOTTA.white()",
  "a constant that still exists is left alone": "Blocks.WHITE_STILL_HERE" not in r,
  "an ambiguous match is refused, not guessed": "Blocks.WHITE_BOTH" not in r and len(refused) == 1,
}
bad = [k for k, v in checks.items() if not v]
print("\n".join(f"  {'FAIL' if k in bad else 'PASS'}  {k}" for k in checks))
sys.exit(len(bad))
PY
n=$?; pass=$((pass + 5 - n)); fail=$((fail + n))

echo "3. gen-color-renames.py: reading real class files"
if command -v javac >/dev/null 2>&1; then
  mk() {  # mk <dir> <blocks-body> <with-collection>
    local d="$1"; mkdir -p "$d/src/net/minecraft/world/level/block" "$d/src/net/minecraft/world/item"
    echo 'package net.minecraft.world.level.block; public class Block {}' > "$d/src/net/minecraft/world/level/block/Block.java"
    echo 'package net.minecraft.world.item; public class Item {}' > "$d/src/net/minecraft/world/item/Item.java"
    echo "package net.minecraft.world.level.block; public class Blocks { $2 }" > "$d/src/net/minecraft/world/level/block/Blocks.java"
    echo 'package net.minecraft.world.item; public class Items { public static final Item STICK = null; }' > "$d/src/net/minecraft/world/item/Items.java"
    [ "$3" = yes ] && echo 'package net.minecraft.world.level.block; public record ColorCollection<T>(T white, T lightBlue) {}' \
        > "$d/src/net/minecraft/world/level/block/ColorCollection.java"
    ( cd "$d/src" && javac -d ../cls $(find . -name '*.java') && cd ../cls && jar cf ../x.jar . ) >/dev/null 2>&1
  }
  mk "$T/old" 'public static final Block WHITE_WOOL = null; public static final Block LIGHT_BLUE_WOOL = null;' no
  mk "$T/new" 'public static final ColorCollection<Block> WOOL = null;' yes
  out="$(python3 tools/gen-color-renames.py --from-jar "$T/old/x.jar" --to-jar "$T/new/x.jar" 2>/dev/null)"
  exp=$'Blocks.LIGHT_BLUE_WOOL\tBlocks.WOOL.lightBlue()\nBlocks.WHITE_WOOL\tBlocks.WOOL.white()'
  [ "$out" = "$exp" ] && ok "fields and record components read from compiled classes" || bad "class-file reader: got [$out]"
elif [ -n "${CI:-}" ]; then
  bad "no javac in CI -- the class-file reader was NOT tested"
else
  echo "  SKIP  no javac here (CI runs it; a skip is not a pass)"
fi

echo "4. shared rows: value-changing renames and an overload no row may rename"
# 1.21.2: getMaxY() is INCLUSIVE (minY + height - 1) where getMaxBuildHeight() was minY + height, so the old call is
# (getMaxY() + 1) -- parenthesised, exact in any expression -- and a whole-operand `getMaxBuildHeight() - 1` is getMaxY();
# a string literal (a mixin descriptor), a method reference and a receiver after `)` are left for javac
python3 - <<'PY' && ok "1.21.3 rows: getMaxBuildHeight() -> (getMaxY() + 1) in any expression (concat, -, *, cast), getMaxBuildHeight() - 1 -> getMaxY(), getMinBuildHeight() -> getMinY(); strings and method refs left" || bad "a getMax/MinBuildHeight row gives the wrong bound"
import re, pathlib, sys
rows = [l for l in pathlib.Path("templates/fork-layer/shared/1.21.3/renames.tsv").read_text(encoding="utf-8").splitlines()
        if l.startswith("re:") and "BuildHeight" in l.split("\t")[0]]
def f(s):
    for r in rows:
        pat, rep = r[3:].split("\t")
        s = re.sub(pat, rep, s)
    return s
cases = [
    ("int maxY = Math.min(p.getY() + range, level.getMaxBuildHeight() - 1);", "int maxY = Math.min(p.getY() + range, level.getMaxY());"),
    ("int y = level.getMaxBuildHeight()-1;", "int y = level.getMaxY();"),
    ("if (box.minY < level.getMinBuildHeight() || box.maxY > level.getMaxBuildHeight()", "if (box.minY < level.getMinY() || box.maxY > (level.getMaxY() + 1)"),
    ("for (int y = level.getMinBuildHeight(); y < level.getMaxBuildHeight(); y++)", "for (int y = level.getMinY(); y < (level.getMaxY() + 1); y++)"),
    ("return this.level().getMaxBuildHeight();", "return (this.level().getMaxY() + 1);"),
    ('String s = "h=" + level.getMaxBuildHeight();', 'String s = "h=" + (level.getMaxY() + 1);'),         # concatenation
    ("int h = level.getMaxBuildHeight() * 2;", "int h = (level.getMaxY() + 1) * 2;"),
    ("int d = top - level.getMaxBuildHeight();", "int d = top - (level.getMaxY() + 1);"),
    ("int d = top - level.getMaxBuildHeight() - 1;", "int d = top - (level.getMaxY() + 1) - 1;"),        # not the whole operand
    ("long l = (long) level.getMaxBuildHeight();", "long l = (long) (level.getMaxY() + 1);"),
    ("return returnLevel.getMaxBuildHeight();", "return (returnLevel.getMaxY() + 1);"),
    ("int r = returnLevel.getMaxBuildHeight() - 1;", "int r = returnLevel.getMaxY();"),
    ("IntSupplier s = level::getMaxBuildHeight;", "IntSupplier s = level::getMaxBuildHeight;"),         # javac names it
    ("f(level::getMinBuildHeight);", "f(level::getMinY);"),
    ('@At(target = "Lnet/minecraft/world/level/Level;getMaxBuildHeight()I")', '@At(target = "Lnet/minecraft/world/level/Level;getMaxBuildHeight()I")'),
    ('log("see getMaxBuildHeight() docs");', 'log("see getMaxBuildHeight() docs");'),
    ("x = foo(a).getMaxBuildHeight();", "x = foo(a).getMaxBuildHeight();"),
]
bad = [(s, f(s), w) for s, w in cases if f(s) != w]
for b in bad:
    print("  in:  %r\n  got: %r\n  want:%r" % b, file=sys.stderr)
sys.exit(0 if len(rows) == 4 and not bad else 1)
PY
# R25: a static factory reference as the whole supplier enters its name like `X::new` (else `Item id not set` at boot)
python3 - <<'PY' && ok "1.21.3 rows: register(\"name\", Factory::create) becomes an entering supplier; a Function-shaped reference is left alone" || bad "the RegIds method-reference row rewrites the wrong shape"
import re, pathlib, sys
rows = [l for l in pathlib.Path("templates/fork-layer/shared/1.21.3/renames.tsv").read_text(encoding="utf-8").splitlines()
        if l.startswith("re:") and "RegIds.enter" in l]
def f(s):
    for r in rows:
        pat, rep = r[3:].split("\t")
        s = re.sub(pat, rep.replace("@MVPKG@", "p"), s)
    return s
cases = [
    ('ITEMS.register("staff",\n        StaffFactory::create\n    );', 'ITEMS.register("staff",\n        () -> p.RegIds.enter("staff") ? null : StaffFactory.create()\n    );'),
    ('ITEMS.register("x", Foo::new);', 'ITEMS.register("x", () -> p.RegIds.enter("x") ? null : new Foo());'),
    ('ITEMS.register("x", Foo::make, props);', 'ITEMS.register("x", Foo::make, props);'),
]
bad = [(s, f(s), w) for s, w in cases if f(s) != w]
for b in bad:
    print("  in:  %r\n  got: %r\n  want:%r" % b, file=sys.stderr)
sys.exit(0 if not bad else 1)
PY
# 26.3: mulPose(Quaternionf) is rotate(Quaternionfc) but mulPose(Matrix4fc)/mulPose(Transformation) stay: whatever the rows
# say (here a fork's broad member row), a matrix argument keeps mulPose -- through prepare-sources.py itself
mkdir -p "$T/mp/src/a" && cat > "$T/mp/src/a/P.java" <<'JAVA'
package a;
class P {
    void f(PoseStack pose, Quaternionf q, Transformation tr) {
        Matrix4f m = new Matrix4f();
        pose.mulPose(Axis.XP.rotationDegrees(90));
        pose.mulPose(q);
        pose.mulPose(new Matrix4f(
                1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1));
        pose.mulPose(m);
        pose.mulPose(tr);
        pose.mulPose(other.last().pose());
    }
}
JAVA
{ cat templates/fork-layer/shared/26.3/renames.tsv; printf 'member:mulPose\trotate\n'; } > "$T/mp/rows.tsv"
python3 templates/fork-layer/tools/prepare-sources.py --src "$T/mp/src" --renames "$T/mp/rows.tsv" --out "$T/mp/out" >/dev/null 2>&1
python3 - "$T/mp/out/a/P.java" <<'PY' && ok "26.3: a mulPose call with a matrix argument keeps mulPose under any row; a quaternion one becomes rotate" || bad "a row renamed mulPose(Matrix4f) to rotate, or missed a quaternion"
import sys
t = open(sys.argv[1], encoding="utf-8").read()
want = ["pose.rotate(Axis.XP.rotationDegrees(90));", "pose.rotate(q);", "pose.mulPose(new Matrix4f(", "pose.mulPose(m);",
        "pose.mulPose(tr);", "pose.mulPose(other.last().pose());"]
miss = [w for w in want if w not in t]
for m in miss:
    print("  missing: " + m, file=sys.stderr)
sys.exit(0 if not miss and "" not in t else 1)
PY

# 26.3 splits invulnerability (CATALOG V123, #359): the 1.21 flag and hurt cooldown keep their meaning under the new names
mkdir -p "$T/inv/src/a"
cat > "$T/inv/src/a/Boss.java" <<'JAVA'
package a;
class Boss extends Mob {
    @Override public boolean isInvulnerable() { return phase == 0; }
    void hit(LivingEntity t) {
        if (!t.isInvulnerable() && !isInvulnerable()) { t.invulnerableTime = 0; }
        this.setInvulnerable(true); setInvulnerable(false);
        invulnerableTime = 10;
        t.setInvulnerableTime(40);
        boolean b = t.isInvulnerableTo(level, src);
    }
}
JAVA
python3 templates/fork-layer/tools/prepare-sources.py --src "$T/inv/src" --renames templates/fork-layer/shared/26.3/renames.tsv --out "$T/inv/out" >/dev/null 2>&1
python3 - "$T/inv/out/a/Boss.java" <<'PY' && ok "26.3: isInvulnerable()/setInvulnerable(/invulnerableTime become the permanent flag and damageCooldownTime; a declaration, setInvulnerableTime and isInvulnerableTo are kept" || bad "the 26.3 invulnerability rows rewrote the wrong thing or missed one"
import sys
t = open(sys.argv[1], encoding="utf-8").read()
want = ["public boolean isInvulnerable() {", "if (!t.isPermanentlyInvulnerable() && !isPermanentlyInvulnerable()) { t.damageCooldownTime = 0; }",
        "this.setPermanentlyInvulnerable(true); setPermanentlyInvulnerable(false);", "damageCooldownTime = 10;",
        "t.setInvulnerableTime(40);", "t.isInvulnerableTo(level, src);"]
miss = [w for w in want if w not in t]
for m in miss:
    print("  missing: " + m, file=sys.stderr)
sys.exit(1 if miss else 0)
PY

# 1.21.11's LivingEntity.INVULNERABLE_DURATION is DAMAGE_COOLDOWN_DURATION in 26.3 (CATALOG V123, #373); a longer name is kept
mkdir -p "$T/invd/src/a"
cat > "$T/invd/src/a/Golem.java" <<'JAVA'
package a;
class Golem extends Mob {
    static final int MY_INVULNERABLE_DURATION_TICKS = 5;
    void hit(LivingEntity t) { t.damageCooldownTime = INVULNERABLE_DURATION / 2; int d = LivingEntity.INVULNERABLE_DURATION; }
}
JAVA
python3 templates/fork-layer/tools/prepare-sources.py --src "$T/invd/src" --renames templates/fork-layer/shared/26.3/renames.tsv --out "$T/invd/out" >/dev/null 2>&1
python3 - "$T/invd/out/a/Golem.java" <<'PY' && ok "26.3: INVULNERABLE_DURATION becomes DAMAGE_COOLDOWN_DURATION, bare and qualified; a longer name containing it is kept" || bad "the 26.3 INVULNERABLE_DURATION row rewrote the wrong thing or missed one"
import sys
t = open(sys.argv[1], encoding="utf-8").read()
want = ["MY_INVULNERABLE_DURATION_TICKS = 5;", "t.damageCooldownTime = DAMAGE_COOLDOWN_DURATION / 2;",
        "int d = LivingEntity.DAMAGE_COOLDOWN_DURATION;"]
miss = [w for w in want if w not in t]
for m in miss:
    print("  missing: " + m, file=sys.stderr)
sys.exit(1 if miss or "INVULNERABLE_DURATION;" in t or "INVULNERABLE_DURATION /" in t else 0)
PY

# a 1.21.1 base's spellings come back up through the 1.21.4, 1.21.5 and 1.21.8 tables (a mod written on 1.21.8 and
# downported to be its ladder's base): ClickEvent/HoverEvent records, getOrLoad's Optional, WorldVersion.name(), deferred
# tooltips. An unrelated getName(), a mod's own renderTooltip(GuiGraphics, ...) and a method-reference thenAccept are kept.
mkdir -p "$T/up/src/a"
cat > "$T/up/src/a/Chat.java" <<'JAVA'
package a;
class Chat extends Screen {
    Style s(String hex, Component name) { return Style.EMPTY.withClickEvent(new ClickEvent(ClickEvent.Action.RUN_COMMAND, "/f add " + hex))
            .withHoverEvent(new HoverEvent(HoverEvent.Action.SHOW_TEXT, Component.literal("Add " + name.getString()))); }
    Style c(String v) { return Style.EMPTY.withClickEvent(new ClickEvent(ClickEvent.Action.COPY_TO_CLIPBOARD, v)); }
    String v(Player p) { return SharedConstants.getCurrentVersion().getName() + p.getName(); }
    void skin(GameProfile gp) {
        mc.getSkinManager().getOrLoad(gp).thenAccept(skin -> SKINS.put(id(gp), skin));
    }
    void ref(GameProfile gp) { mc.getSkinManager().getOrLoad(gp).thenAccept(this::keep); }
    public void render(GuiGraphics g, int x, int y, float p) { g.renderTooltip(this.font, Component.literal("hi"), x, y); }
    void renderTooltip(GuiGraphics g, int x, int y) {}
    void own(GuiGraphics g) { this.renderTooltip(g, 1, 2); }
}
JAVA
prev="$T/up/src"
for v in 1.21.4 1.21.5 1.21.8; do
  python3 templates/fork-layer/tools/prepare-sources.py --src "$prev" --renames templates/fork-layer/shared/$v/renames.tsv --out "$T/up/$v" >/dev/null 2>&1
  prev="$T/up/$v"
done
python3 - "$T/up/1.21.8/a/Chat.java" <<'PY' && ok "a 1.21.1 base carried up to 1.21.8: ClickEvent/HoverEvent records, getOrLoad's Optional, WorldVersion.name(), deferred tooltips; an unrelated getName(), a method reference and a mod's own renderTooltip kept" || bad "the 1.21.4/1.21.5/1.21.8 rows for a 1.21.1 base rewrote the wrong thing or missed one"
import sys
t = open(sys.argv[1], encoding="utf-8").read()
want = ['new ClickEvent.RunCommand("/f add " + hex)', 'new HoverEvent.ShowText(Component.literal("Add " + name.getString()))',
        "new ClickEvent.CopyToClipboard(v)", "getCurrentVersion().name() + p.getName()",
        "thenAccept(mv$skin -> mv$skin.ifPresent(skin -> SKINS.put(id(gp), skin)));", ".getOrLoad(gp).thenAccept(this::keep);",
        'g.setTooltipForNextFrame(this.font, Component.literal("hi"), x, y);', "void renderTooltip(GuiGraphics g, int x, int y) {}",
        "this.renderTooltip(g, 1, 2);"]
miss = [w for w in want if w not in t]
for m in miss:
    print("  missing: " + m, file=sys.stderr)
sys.exit(1 if miss or "Action." in t else 0)
PY

# the guard's mark is its own: a mod's private-use glyph (U+E000) in a string, in a file with a mulPose call, is kept
python3 - "$T" <<'PY' && ok "prepare-sources: a literal U+E000 glyph is kept byte for byte in a file the mulPose guard marks" || bad "the overload guard deleted a mod's own U+E000 character"
import pathlib, subprocess, sys
t = pathlib.Path(sys.argv[1]) / "gl"
(t / "src/a").mkdir(parents=True)
src = 'package a;\nclass G {\n    String s = " Mana";\n    void f() { pose.mulPose(new Matrix4f()); pose.mulPose(q); }\n}\n'
(t / "src/a/G.java").write_text(src, encoding="utf-8")
(t / "rows.tsv").write_text("member:mulPose\trotate\n", encoding="utf-8")
subprocess.run([sys.executable, "templates/fork-layer/tools/prepare-sources.py", "--src", str(t / "src"), "--renames",
                str(t / "rows.tsv"), "--out", str(t / "out")], capture_output=True, text=True, encoding="utf-8", check=True)
got = (t / "out/a/G.java").read_text(encoding="utf-8")
sys.exit(0 if got == src.replace("mulPose(q)", "rotate(q)") else 1)
PY

# 1.21.9's authlib 7: GameProfile is a record, so getName()/getId()/getProperties() on ANY receiver of getGameProfile()
# become name()/id()/properties() (#400: rows for named receivers only missed `sp.`); a bare getName() is never touched
mkdir -p "$T/gp/src/a"
cat > "$T/gp/src/a/Who.java" <<'JAVA'
package a;
class Who {
    String a(ServerPlayer sp) { return sp.getGameProfile().getName(); }
    java.util.UUID b() { return this.owner().getGameProfile().getId(); }
    Object c(Player p) { return p.getGameProfile().getProperties(); }
    String d(Block b) { return b.getName().getString(); }
}
JAVA
python3 templates/fork-layer/tools/prepare-sources.py --src "$T/gp/src" --renames templates/fork-layer/shared/1.21.10/renames.tsv --out "$T/gp/out" >/dev/null 2>&1
python3 - "$T/gp/out/a/Who.java" <<'PY' && ok "1.21.10: getGameProfile().getName()/getId()/getProperties() on any receiver become the record accessors; a bare getName() is kept" || bad "the 1.21.10 GameProfile rows rewrote the wrong thing or missed one"
import sys
t = open(sys.argv[1], encoding="utf-8").read()
want = ["sp.getGameProfile().name();", "this.owner().getGameProfile().id();", "p.getGameProfile().properties();",
        "b.getName().getString();"]
miss = [w for w in want if w not in t]
for m in miss:
    print("  missing: " + m, file=sys.stderr)
sys.exit(1 if miss else 0)
PY

echo
echo "renames self-test: $pass passed, $fail failed"
[ "$fail" = 0 ] || exit 1
