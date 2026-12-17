#!/usr/bin/env python3
"""Put vanilla's spawn-egg template back on Minecraft 1.21.5+: the supported way to get spawn eggs that look
exactly like they did on 1.21.1, in the mod's own colours.

    python3 tools/vanilla-egg-template.py --out src/main/resources            # write the three files
    python3 tools/vanilla-egg-template.py --out src/main/resources --check    # offline: are they there and exact?
    python3 tools/vanilla-egg-template.py --out DIR --jar ~/.minecraft/versions/1.21.1/1.21.1.jar

WHY THIS EXISTS (CATALOG V42c)
    Up to 1.21.4 every modded egg was `{"parent": "minecraft:item/template_spawn_egg"}`: one greyscale egg body
    (`item/spawn_egg`, with holes where the spots go) and one layer of spots (`item/spawn_egg_overlay`), tinted per
    egg from the two colours the item constructor takes. 1.21.5 deleted the template and both textures (vanilla's
    eggs became one hand-drawn sprite per mob), so every modded egg became the missing cube. The tint half is already
    data: the egg's `assets/<ns>/items/<id>.json` carries its two colours as `minecraft:constant` tints
    (gen-client-items.py --egg-tints, fork-port's layer_client_items). This tool supplies the other half.

    It writes the three deleted files, byte for byte, back at their old paths under `assets/minecraft/`:

      assets/minecraft/models/item/template_spawn_egg.json
      assets/minecraft/textures/item/spawn_egg.png
      assets/minecraft/textures/item/spawn_egg_overlay.png

    so an egg model that says `minecraft:item/template_spawn_egg` resolves exactly as it did on 1.21.1, on every
    version, with no per-mod template, namespace or drawing. Two mods that both ship them ship identical bytes, so the
    resource-pack order between them does not matter; and no vanilla version from 1.21.5 on has a file at those paths
    to override.

    Earlier ports drew a lookalike egg instead. A drawn egg never matches: the spots in particular came out as a grid
    of equal squares, and players noticed. Copying the real files is the supported method.

WHERE THE BYTES COME FROM
    Mojang's official 1.21.1 client jar. Each of the three files is checked against a pinned sha1 whatever the source,
    so every port gets exactly the same three files. Sources, in order: --jar; this tool's cache (`$MMVU_CACHE`,
    default `~/.mmvu/cache`); the official launcher's `versions/1.21.1/1.21.1.jar` (or `$MINECRAFT_DIR`'s);
    else a download of the client jar from its content-addressed Mojang URL (sha1 pinned, ~27 MB, once: the three
    files are cached and the jar is not kept; `MMVU_OFFLINE=1` forbids the download). --check never reads the
    network.

    These are Mojang's textures. Shipping them in a mod jar is shipping Mojang art; do that knowingly (a port kept for
    your own game is the case this was made for).

Standard library only. Exit: 0 written / all present and exact; 1 --check found a file missing or different;
2 could not run (no source for the bytes).
"""
import argparse, hashlib, io, os, pathlib, platform, sys, tempfile, urllib.request, zipfile

JAR_URL = "https://piston-data.mojang.com/v1/objects/30c73b1c5da787909b2f73340419fdf13b9def88/client.jar"
JAR_SHA1 = "30c73b1c5da787909b2f73340419fdf13b9def88"   # Minecraft 1.21.1 client
FILES = {   # path under the resources root -> sha1 of vanilla 1.21.1's bytes
    "assets/minecraft/models/item/template_spawn_egg.json": "c752e01c2e3e177534333e14176f47e542dd77ed",
    "assets/minecraft/textures/item/spawn_egg.png": "cd1dfbef549f5afe2d77ca6cc692933eadaebc83",
    "assets/minecraft/textures/item/spawn_egg_overlay.png": "804f964dab97aa5b1ca59aa3c81c377694ebcfd0",
}
EGG_PARENTS = ("minecraft:item/template_spawn_egg", "item/template_spawn_egg")


class Unavailable(Exception):
    """No source for the bytes (no jar, no cache, no network)."""


def sha1(b):
    return hashlib.sha1(b).hexdigest()


def _from_jar(path):
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        if not all(rel in names for rel in FILES):
            return None
        got = {rel: z.read(rel) for rel in FILES}
    return got if all(sha1(got[rel]) == FILES[rel] for rel in FILES) else None


def _launcher_jars():
    home = pathlib.Path.home()
    dirs = [os.environ.get("MINECRAFT_DIR")]
    if platform.system() == "Darwin":
        dirs.append(home / "Library/Application Support/minecraft")
    elif os.name == "nt":
        dirs.append(pathlib.Path(os.environ.get("APPDATA", home / "AppData/Roaming")) / ".minecraft")
    dirs.append(home / ".minecraft")
    return [pathlib.Path(d).expanduser() / "versions/1.21.1/1.21.1.jar" for d in dirs if d]


def cache_dir():
    return pathlib.Path(os.environ.get("MMVU_CACHE") or pathlib.Path.home() / ".mmvu/cache") / "vanilla-egg-template"


def _from_cache():
    c = cache_dir()
    got = {}
    for rel, want in FILES.items():
        p = c / rel
        if not p.is_file():
            return None
        b = p.read_bytes()
        if sha1(b) != want:
            return None
        got[rel] = b
    return got


def _to_cache(got):
    try:
        for rel, b in got.items():
            p = cache_dir() / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b)
    except OSError:
        pass                                   # a read-only home is no reason to fail the port


def _download():
    with tempfile.TemporaryDirectory() as d:
        jar = pathlib.Path(d) / "client.jar"
        h = hashlib.sha1()
        with urllib.request.urlopen(JAR_URL, timeout=300) as r, open(jar, "wb") as f:
            for b in iter(lambda: r.read(1 << 20), b""):
                h.update(b)
                f.write(b)
        if h.hexdigest() != JAR_SHA1:
            raise Unavailable(f"the 1.21.1 client jar's sha1 is {h.hexdigest()}, want {JAR_SHA1}")
        got = _from_jar(jar)
    if got is None:
        raise Unavailable("the 1.21.1 client jar does not hold the three template files with their pinned sha1s")
    return got


def files(jar=None, network=True):
    """-> {path under the resources root: vanilla 1.21.1's bytes}, every one sha1-checked. Raises Unavailable."""
    if jar is not None:
        got = _from_jar(jar) if pathlib.Path(jar).is_file() else None
        if got is None:
            raise Unavailable(f"{jar}: not a 1.21.1 client jar holding the egg template (sha1s pinned)")
        _to_cache(got)
        return got
    got = _from_cache()
    if got:
        return got
    for p in _launcher_jars():
        if p.is_file():
            try:
                got = _from_jar(p)
            except (OSError, zipfile.BadZipFile):
                got = None
            if got:
                _to_cache(got)
                return got
    if not network or os.environ.get("MMVU_OFFLINE"):
        raise Unavailable("no 1.21.1 client jar here and nothing cached (offline)")
    try:
        got = _download()
    except (OSError, ValueError) as e:
        raise Unavailable(f"could not download the 1.21.1 client jar: {e}")
    _to_cache(got)
    return got


def uses_template(models_root):
    """True when any item model under <resources>/assets/*/models/item parents vanilla's egg template."""
    import json
    root = pathlib.Path(models_root) / "assets"
    for f in sorted(root.glob("*/models/item/**/*.json")) if root.is_dir() else []:
        try:
            parent = json.loads(f.read_text(encoding="utf-8")).get("parent")
        except (ValueError, OSError, AttributeError):
            continue
        if parent in EGG_PARENTS:
            return True
    return False


def check(out):
    bad = []
    for rel, want in FILES.items():
        p = pathlib.Path(out) / rel
        if not p.is_file():
            bad.append(f"{p}: missing")
        elif sha1(p.read_bytes()) != want:
            bad.append(f"{p}: not vanilla 1.21.1's (sha1 {sha1(p.read_bytes())[:8]}, want {want[:8]})")
    return bad


def write(out, got):
    n = 0
    for rel, b in got.items():
        p = pathlib.Path(out) / rel
        if p.is_file() and p.read_bytes() == b:
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b)
        n += 1
    return n


def self_check():
    import json
    fails = []
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        fake = {rel: f"fake {rel}".encode() for rel in FILES}
        jar = d / "client.jar"
        with zipfile.ZipFile(jar, "w") as z:
            for rel, b in fake.items():
                z.writestr(rel, b)
        try:
            files(jar=jar)
            fails.append("a jar whose files do not match the pinned sha1s was accepted")
        except Unavailable:
            pass
        out = d / "res"
        if len(check(out)) != len(FILES):
            fails.append("--check passed an empty tree")
        for rel, b in fake.items():
            (out / rel).parent.mkdir(parents=True, exist_ok=True)
            (out / rel).write_bytes(b)
        if len(check(out)) != len(FILES):
            fails.append("--check passed files that are not vanilla's")
        md = out / "assets/examplemod/models/item"
        md.mkdir(parents=True)
        (md / "sword.json").write_text('{"parent": "item/handheld"}', encoding="utf-8")
        if uses_template(out):
            fails.append("uses_template: a tree with no egg said yes")
        (md / "mob_spawn_egg.json").write_text(json.dumps({"parent": "item/template_spawn_egg"}), encoding="utf-8")
        if not uses_template(out):
            fails.append("uses_template: a bare item/template_spawn_egg parent was missed")
    for f in fails:
        print("vanilla-egg-template --self-check FAILED: " + f, file=sys.stderr)
    if not fails:
        print("vanilla-egg-template --self-check: OK (sha1 pins enforced on jar and tree; egg parents found)")
    return 1 if fails else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", help="the resources root (holds assets/), e.g. src/main/resources or an overlay's")
    ap.add_argument("--jar", help="a Minecraft 1.21.1 client jar to read instead of finding or downloading one")
    ap.add_argument("--check", action="store_true", help="verify the three files are present and exact; offline")
    ap.add_argument("--self-check", action="store_true")
    a = ap.parse_args()
    if a.self_check:
        return self_check()
    if not a.out:
        ap.error("--out is required")
    if a.check:
        bad = check(a.out)
        for b in bad:
            print("vanilla-egg-template --check: " + b, file=sys.stderr)
        if bad:
            print(f"  run: python3 {sys.argv[0]} --out {a.out}", file=sys.stderr)
            return 1
        print(f"vanilla-egg-template --check: {len(FILES)} files present, all vanilla 1.21.1's")
        return 0
    try:
        got = files(jar=a.jar)
    except Unavailable as e:
        print(f"vanilla-egg-template: {e}", file=sys.stderr)
        return 2
    n = write(a.out, got)
    print(f"vanilla-egg-template: {n} of {len(FILES)} file(s) written under {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
