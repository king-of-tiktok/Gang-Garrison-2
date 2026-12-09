#!/usr/bin/env python3
"""Prepare a copy of the GG2 source tree for ENIGMA.

Stopgap for ENIGMA bugs, so the repo source stays the untouched GM8 game.
Every change happens on a copy, in this order:

1. patches/*.patch: hand-written changes (menu actions without
   execute_string, plugins disabled, ...), marked TODO(enigma) or
   PLUGINS(disabled) in the patched code.
2. rewrites: renames (char, fct_ bindings, headless helpers).
3. PATCHES: small edits that match rewritten text.

ENIGMA's own bugs are fixed in the jaasonw/enigma-dev fork (gg2-fixes).

Usage: prebuild.py <Source/gg2> <out dir> [--stub-extensions] [--headless]
                   [--faucet-src <Faucet checkout>] [--native-ext <dir>] [--android]
"""

import argparse
import html
import re
import shutil
import subprocess
import sys
from pathlib import Path

# Faucet Networking API. Prefixed with fct_ because buffer_* etc. clash with
# ENIGMA built-ins (this matches Faucet's own fct_ variant).
FAUCET = """append_file_to_buffer bit_get bit_set buffer_bytes_left buffer_clear
buffer_create buffer_destroy buffer_set_readpos buffer_size build_ubyte
debug_handles ipv4_lookup_create ipv6_lookup_create ip_is_v4 ip_is_v6
ip_lookup_create ip_lookup_destroy ip_lookup_has_next ip_lookup_next_result
ip_lookup_ready mac_addrs read_base64 read_byte read_double read_float read_hex
read_int read_short read_string read_ubyte read_uint read_ushort
set_little_endian set_little_endian_global socket_accept socket_connecting
socket_destroy socket_destroy_abortive socket_error socket_handle_io
socket_has_error socket_local_port socket_receivebuffer_size socket_remote_ip
socket_remote_port socket_send socket_sendbuffer_limit socket_sendbuffer_size
tcp_connect tcp_eof tcp_listen tcp_listening_v4 tcp_listening_v6 tcp_receive
tcp_receive_available tcp_set_nodelay udp_bind udp_broadcast udp_receive
udp_send write_base64 write_buffer write_buffer_part write_buffer_to_file
write_byte write_double write_float write_hex write_int write_short
write_string write_ubyte write_uint write_ushort read_binary_string
read_cstring read_delimited_binary_string read_delimited_string
write_binary_string""".split()
FAUCET_NAMES = ["fct_" + f for f in FAUCET]

# Other extension functions with no native build yet (Faucet Forwarding).
OTHER_EXTENSIONS = """upnp_set_description upnp_discover upnp_error_string
upnp_forward_port upnp_release_port""".split()

# GG2DLL: GM8 gets these from the .gex; ENIGMA builds load libgg2dll.<lib-ext>
# (built by build.sh next to the game) with external_define on first use.
GG2DLL_FUNCS = {  # GML name: (C symbol, return type, argument types)
    "GG2DLL_compute_MD5": ("compute_MD5", "ty_string", ["ty_string"]),
    "GG2DLL_embed_PNG_leveldata": (
        "embed_PNG_leveldata",
        "ty_real",
        ["ty_string", "ty_string"],
    ),
    "GG2DLL_extract_PNG_leveldata": (
        "extract_PNG_leveldata",
        "ty_string",
        ["ty_string", "ty_string"],
    ),
    "GG2DLL_log_message": ("log_message", "ty_real", ["ty_string"]),
}


FAUCET_EXPORT_RE = re.compile(
    r'(?:DLLEXPORT|extern "C" __attribute__\(\(visibility\("default"\)\)\))\s+'
    r"(double|const char\s*\*|char\s*\*)\s*(\w+)\s*\(([^)]*)\)"
)


def faucet_exports(faucet_src):
    """Exported C signatures in Faucet's source: name -> (ret, [arg types])."""
    exports = {}
    for f in sorted(Path(faucet_src, "faucet").rglob("*.cpp")):
        for m in FAUCET_EXPORT_RE.finditer(f.read_text(encoding="utf-8")):
            args = [a.strip() for a in m.group(3).split(",") if a.strip()]
            exports[m.group(2)] = (
                "ty_string" if "char" in m.group(1) else "ty_real",
                ["ty_string" if "char" in a else "ty_real" for a in args],
            )
    return exports


def unavailable_faucet_scripts(exports):
    """Faucet functions that were GML scripts in the .gex (not used by GG2)."""
    return {
        "fct_" + name: f'show_error("fct_{name} is not available in ENIGMA builds", true);\n'
        for name in FAUCET
        if name not in exports
    }


def faucet_scripts(faucet_src, lib_ext):
    """fct_* bindings to libfaucetnet.<lib_ext> (built by build.sh), from the exported
    C signatures in Faucet's source. Faucet functions that were GML scripts in
    the .gex (not used by GG2) raise an error instead."""
    exports = faucet_exports(faucet_src)
    init = ["var dll;", f'dll = program_directory + "/libfaucetnet{lib_ext}";']
    scripts = unavailable_faucet_scripts(exports)
    for name in FAUCET:
        gml = "fct_" + name
        if name not in exports:
            continue
        ret, args = exports[name]
        handle = f"global.{gml}_fn"
        types = "".join(f", {t}" for t in args)
        init.append(
            f'{handle} = external_define(dll, "{name}", dll_cdecl, {ret}, '
            f"{len(args)}{types});"
        )
        call_args = "".join(f", argument{i}" for i in range(len(args)))
        scripts[gml] = (
            "// ENIGMA-only binding, generated by prebuild.py\n"
            "if (!global.faucet_ready) faucet_init();\n"
            f"return external_call({handle}{call_args});\n"
        )
    init += [
        'external_call(external_define(dll, "dllStartup", dll_cdecl, ty_real, 0));',
        "global.faucet_ready = true;",
    ]
    scripts["faucet_init"] = "\n".join(init) + "\n"
    return scripts


def gg2dll_scripts(lib_ext):
    init = ["var dll;", f'dll = program_directory + "/libgg2dll{lib_ext}";']
    scripts = {}
    for gml, (sym, ret, args) in GG2DLL_FUNCS.items():
        handle = f"global.{gml.lower()}_fn"
        init.append(
            f'{handle} = external_define(dll, "{sym}", dll_cdecl, {ret}, '
            f"{len(args)}, {', '.join(args)});"
        )
        call_args = "".join(f", argument{i}" for i in range(len(args)))
        scripts[gml] = (
            "// ENIGMA-only binding, generated by prebuild.py\n"
            "if (!global.gg2dll_ready) gg2dll_init();\n"
            f"return external_call({handle}{call_args});\n"
        )
    init.append("global.gg2dll_ready = true;")
    scripts["gg2dll_init"] = "\n".join(init) + "\n"
    return scripts


C_TYPES = {"ty_real": "double", "ty_string": "const char *"}
CXX_TYPES = {"ty_real": "double", "ty_string": "std::string"}


def native_extension(faucet_src, ext_dir):
    """ENIGMA extension with fct_* and GG2DLL_* as built-in functions that call
    Faucet and GG2DLL compiled into the game (build.sh adds their sources), for
    targets that can't load them with external_define."""
    exports = faucet_exports(faucet_src)
    funcs = [("fct_" + n, n, *exports[n], True) for n in FAUCET if n in exports]
    funcs += [(gml, sym, ret, args, False) for gml, (sym, ret, args) in GG2DLL_FUNCS.items()]

    def params(args):
        return ", ".join(f"{CXX_TYPES[t]} a{i}" for i, t in enumerate(args))

    header = ["#include <string>", "", "namespace enigma_user {"]
    header += [f"{CXX_TYPES[ret]} {gml}({params(args)});" for gml, _, ret, args, _ in funcs]
    header += ["}  // namespace enigma_user", ""]

    body = [
        "// Generated by prebuild.py: GML-callable wrappers for Faucet and GG2DLL.",
        '#include "include.h"',
        "",
        'extern "C" {',
        "double dllStartup();",
    ]
    body += [
        f"{C_TYPES[ret]} {sym}({', '.join(C_TYPES[t] for t in args)});"
        for _, sym, ret, args, _ in funcs
    ]
    body += [
        "}",
        "",
        "static void faucet_start() {",
        "  static const bool started = (dllStartup(), true);",
        "  (void)started;",
        "}",
        "",
        "namespace enigma_user {",
    ]
    for gml, sym, ret, args, faucet in funcs:
        call_args = ", ".join(
            f"a{i}.c_str()" if t == "ty_string" else f"a{i}" for i, t in enumerate(args)
        )
        call = f"{sym}({call_args})"
        body.append(f"{CXX_TYPES[ret]} {gml}({params(args)}) {{")
        if faucet:
            body.append("  faucet_start();")
        if ret == "ty_string":
            body += [f"  const char *r = {call};", '  return r ? r : "";']
        else:
            body.append(f"  return {call};")
        body.append("}")
    body += ["}  // namespace enigma_user", ""]

    ext_dir.mkdir(parents=True, exist_ok=True)
    (ext_dir / "include.h").write_text("\n".join(header), encoding="utf-8")
    (ext_dir / "wrappers.cpp").write_text("\n".join(body), encoding="utf-8")
    return unavailable_faucet_scripts(exports)


# GG2 scripts ENIGMA provides natively (GG2's versions use execute_string).
DROP_SCRIPTS = ["asset_get_index"]

# GM8 functions ENIGMA doesn't have, added as scripts of the same name.
COMPAT = {
    # Message box styling: cosmetic, ENIGMA uses native dialogs.
    **dict.fromkeys(
        [
            "message_background",
            "message_button",
            "message_text_font",
            "message_button_font",
            "message_input_font",
        ],
        "// no-op: ENIGMA uses native dialogs\n",
    ),
    # GM8 splash windows: open the page in the browser instead.
    "action_splash_web": "url_open(argument0);\n",
    "splash_show_web": "url_open(argument0);\n",
    "splash_set_main": "// no-op: no splash window\n",
    "splash_set_interrupt": "// no-op: no splash window\n",
    # Included files are shipped next to the binary instead of embedded.
    "export_include_file_location": "return file_copy(program_directory + "
    '"/" + argument0, argument1);\n',
}

# Extension stubs that need a non-zero result to fail cleanly.
STUB_OVERRIDES = {
    "upnp_error_string": 'return "UPnP port forwarding is not supported in this'
    ' build.";\n',
}

# Headless builds: no file dialogs, ask on the console.
HEADLESS_HELPERS = {
    "get_open_filename": (
        "gml_get_open_filename",
        'return get_string("File to open:", "");\n',
    ),
    "get_save_filename": (
        "gml_get_save_filename",
        'return get_string("File to save:", argument1);\n',
    ),
}

# Platform differences for ENIGMA (Linux) builds, applied to the build copy:
# (file, old text, new text). Each must match exactly once.
PATCH_DIR = Path(__file__).resolve().parent / "patches"

# Edits applied after the rewrites, so they match rewritten names (fct_).
PATCHES = [
    (
        "Scripts/Client/ClientBeginStep.gml",
        "switch(fct_read_ubyte(global.serverSocket)) {",
        'packetType = fct_read_ubyte(global.serverSocket); '
        'GG2DLL_log_message("Received server packet " + '
        'string(packetType)); switch(packetType) {',
    ),
    (
        "Scripts/Serialization/deserializeState.gml",
        "    with(MovingPlatform)\n        event_user(11);\n}",
        "    with(MovingPlatform)\n        event_user(11);\n}\n"
        'if(argument0 == 8) GG2DLL_log_message("FULL after players");',
    ),
    (
        "Scripts/Serialization/deserializeState.gml",
        "    deserialize(IntelligenceBlue);",
        "    deserialize(IntelligenceBlue);\n"
        '    GG2DLL_log_message("FULL after intel");',
    ),
    (
        "Scripts/Serialization/deserializeState.gml",
        "    with (HUD)\n        event_user(13);\n    \n    // read in",
        "    with (HUD)\n        event_user(13);\n"
        '    GG2DLL_log_message("FULL after HUD");\n'
        "    \n    // read in",
    ),
    (
        "Scripts/Serialization/deserializeState.gml",
        "        global.classlimits[a] = fct_read_ubyte(global.tempBuffer);",
        "        global.classlimits[a] = fct_read_ubyte(global.tempBuffer);\n"
        '    GG2DLL_log_message("FULL complete");',
    ),
    (
        "Scripts/Client/ClientBeginStep.gml",
        'promptRestartOrQuit("The Server sent unexpected data.");',
        'GG2DLL_log_message("Unexpected server packet " + '
        'string(packetType)); '
        'promptRestartOrQuit("The Server sent unexpected data (packet " + '
        'string(packetType) + ").");',
    ),
    # The updater downloads the Windows release zip and unpacks it with 7za.exe;
    # send Linux players to the releases page instead.
    (
        "Objects/Menus/Main Menu Elements/DevMessagePopup.events/"
        "Mouse global left pressed.xml",
        "room_goto(UpdaterRoom);",
        'url_open("https://github.com/Gang-Garrison-2/Gang-Garrison-2/releases");',
    ),
]

# GM8 strings have no escapes and may span lines.
SKIP_RE = re.compile(r'//[^\n]*|/\*.*?\*/|"[^"]*"|\'[^\']*\'', re.S)
CODE_TAG_RE = re.compile(
    r'(<argument kind="STRING">)(.*?)(</argument>)'
    r"|(<creationCode>)(.*?)(</creationCode>)",
    re.S,
)


def word_re(words):
    return re.compile(
        r"\b(" + "|".join(sorted(map(re.escape, words), key=len, reverse=True)) + r")\b"
    )


class Rewriter:
    def __init__(self, renames):
        self.rename_re = word_re(renames)
        self.renames = renames

    def code(self, text):
        out, last = [], 0
        for m in SKIP_RE.finditer(text):
            out += [self.rename_re.sub(lambda r: self.renames[r.group(1)], text[last : m.start()]), m.group(0)]
            last = m.end()
        out.append(self.rename_re.sub(lambda r: self.renames[r.group(1)], text[last:]))
        return "".join(out)


def apply_source_patches(out):
    # The repo source stays identical to the GM8 game; every hand-written
    # ENIGMA fix lives in patches/, applied in order to the build copy.
    for patch in sorted(PATCH_DIR.glob("*.patch")):
        with patch.open("rb") as f:
            result = subprocess.run(
                ["patch", "-s", "-p3", "--binary", "--forward",
                 "--no-backup-if-mismatch", "-r", "-", "-d", str(out)],
                stdin=f,
            )
        if result.returncode:
            sys.exit(f"prebuild: {patch.name} does not apply; refresh it against Source/gg2")


# Android builds: gamepad play on a handheld (Retroid-style twin-stick:
# left stick moves and jumps on up, right stick aims, R2 fire, L2 special).
# Buttons press GG2's own bound keys, so menus, Esc and rebinding keep working;
# triggers fire and the right stick aims, replacing the mouse until it moves.
GAMEPAD_INPUT = """// Twin-stick gamepad, added by prebuild.py for Android builds.
var pad, i, held, keys, n, lx, ly, rx, ry, mag;
pad = -1;
for (i = 0; i < 4; i += 1)
    if (gamepad_is_connected(i)) { pad = i; break; }
if (pad < 0) {
    global.gp_attack = false;
    global.gp_special = false;
    global.gp_attack_pressed = false;
    global.gp_special_pressed = false;
    global.gp_aiming = false;
    gamepad_crosshair();
    exit;
}

lx = gamepad_axis_value(pad, gp_axislh);
ly = gamepad_axis_value(pad, gp_axislv);
n = 0;
// Left stick up jumps (like W), so both thumbs stay on the sticks; A jumps
// too. Diagonals between 30 and 60 degrees run and jump at once.
held[n] = gamepad_button_check(pad, gp_face1) || ly < -0.5;
                                                   keys[n] = global.jump;        n += 1;
held[n] = gamepad_button_check(pad, gp_face2);     keys[n] = global.taunt;       n += 1;
held[n] = gamepad_button_check(pad, gp_face3);     keys[n] = global.medic;       n += 1;
held[n] = gamepad_button_check(pad, gp_face4);     keys[n] = global.drop;        n += 1;
held[n] = gamepad_button_check(pad, gp_shoulderl); keys[n] = global.chat1;       n += 1;
held[n] = gamepad_button_check(pad, gp_shoulderr); keys[n] = global.chat2;       n += 1;
held[n] = gamepad_button_check(pad, gp_padd);      keys[n] = global.chat3;       n += 1;
held[n] = gamepad_button_check(pad, gp_padl);      keys[n] = global.changeTeam;  n += 1;
held[n] = gamepad_button_check(pad, gp_padr);      keys[n] = global.changeClass; n += 1;
held[n] = gamepad_button_check(pad, gp_start);     keys[n] = vk_escape;          n += 1;
held[n] = gamepad_button_check(pad, gp_select);    keys[n] = global.showScores;  n += 1;
held[n] = lx < -0.5;                               keys[n] = global.left;        n += 1;
held[n] = lx > 0.5;                                keys[n] = global.right;       n += 1;
held[n] = ly > 0.5;                                keys[n] = global.down;        n += 1;
for (i = 0; i < n; i += 1) {
    // Bindings to mouse buttons (MOUSE_LEFT/RIGHT) have no key to press.
    if (held[i] != global.gp_held[i] && keys[i] < MOUSE_LEFT) {
        if (held[i]) keyboard_key_press(keys[i]);
        else keyboard_key_release(keys[i]);
    }
    global.gp_held[i] = held[i];
}

held[0] = gamepad_axis_value(pad, gp_shoulderrb) > 0.5;
held[1] = gamepad_axis_value(pad, gp_shoulderlb) > 0.5;
global.gp_attack_pressed = held[0] && !global.gp_attack;
global.gp_special_pressed = held[1] && !global.gp_special;
global.gp_attack = held[0];
global.gp_special = held[1];

// Right stick aims around the view centre (the player) at a fixed radius,
// so the crosshair sits where the eye expects it; it keeps the last
// direction when released. Touching the screen hands aim back to the mouse.
rx = gamepad_axis_value(pad, gp_axisrh);
ry = gamepad_axis_value(pad, gp_axisrv);
mag = sqrt(rx * rx + ry * ry);
if (mag > 0.25) {
    global.gp_aimdx = rx / mag * GAMEPAD_AIM_RADIUS;
    global.gp_aimdy = ry / mag * GAMEPAD_AIM_RADIUS;
    global.gp_aiming = true;
} else if (window_mouse_get_x() != global.gp_mousex || window_mouse_get_y() != global.gp_mousey) {
    global.gp_aiming = false;
}
global.gp_mousex = window_mouse_get_x();
global.gp_mousey = window_mouse_get_y();
gamepad_crosshair();
"""

# GG2's crosshair is the cursor sprite, drawn at the mouse. While the stick
# aims, hide it and let PlayerControl draw it at the aim point instead.
GAMEPAD_CROSSHAIR = """var show;
show = global.gp_aiming && !instance_exists(MenuController) && !instance_exists(DeathCam);
if (show) {
    if (cursor_sprite == CrosshairS) {
        cursor_sprite = -1;
        global.gp_crosshair = true;
    }
} else if (global.gp_crosshair) {
    if (cursor_sprite == -1 && !instance_exists(DeathCam)) cursor_sprite = CrosshairS;
    global.gp_crosshair = false;
}
"""

GAMEPAD_CROSSHAIR_DRAW = """if (global.gp_crosshair)
    draw_sprite(CrosshairS, 0, gamepad_aim_x(0), gamepad_aim_y(0));
"""

# Game pixels from the player; mid-range on GG2's 864x486 16:9 view.
GAMEPAD_AIM_RADIUS = 120

ANDROID_SCRIPTS = {
    "gamepad_input": GAMEPAD_INPUT.replace("GAMEPAD_AIM_RADIUS", str(GAMEPAD_AIM_RADIUS)),
    "gamepad_crosshair": GAMEPAD_CROSSHAIR,
    "gamepad_aim_x": "if (global.gp_aiming) return view_xview[0] + view_wview[0]/2 + global.gp_aimdx;\nreturn argument0;\n",
    "gamepad_aim_y": "if (global.gp_aiming) return view_yview[0] + view_hview[0]/2 + global.gp_aimdy;\nreturn argument0;\n",
}

PLAYER_CONTROL = "Objects/InGameElements/PlayerControl"
BEGIN_STEP = PLAYER_CONTROL + ".events/Begin Step.xml"
CHARACTER_END_STEP = "Objects/InGameElements/Character.events/End Step.xml"
INPUTSTATE = "Scripts/Message Builders/ClientInputstate.gml"
AIM_CENTER = "view_xview[0]+view_wview[0]/2, view_yview[0]+view_hview[0]/2, "

ANDROID_PATCHES = [
    # A handheld's screen is 16:9: default the in-game view to GG2's 16:9
    # option (players can still pick another in Options).
    (
        "Scripts/Game/game_init.gml",
        'global.resolutionkind = ini_read_real("Settings", "Resolution", 1);',
        'global.resolutionkind = ini_read_real("Settings", "Resolution", 3);',
    ),
    # PlayerControl draws the gamepad crosshair, above every overlay like a cursor.
    (
        PLAYER_CONTROL + ".xml",
        "<visible>false</visible>\n  <depth>0</depth>",
        "<visible>true</visible>\n  <depth>-200000</depth>",
    ),
    # Before the menu check, so Start can close the in-game menu.
    (
        BEGIN_STEP,
        '<argument kind="STRING">if(instance_exists(MenuController))',
        '<argument kind="STRING">gamepad_input();\nif(instance_exists(MenuController))',
    ),
    (
        BEGIN_STEP,
        "            if(mouse_check_button_pressed(mb_right) and global.special == MOUSE_RIGHT)\n"
        "                inputSpecial();\n",
        "            if(mouse_check_button_pressed(mb_right) and global.special == MOUSE_RIGHT)\n"
        "                inputSpecial();\n"
        "            if(global.gp_attack) keybyte |= $10;\n"
        "            if(global.gp_special) keybyte |= $08;\n"
        "            if(global.gp_special_pressed) inputSpecial();\n",
    ),
    (
        BEGIN_STEP,
        "        if(mouse_check_button_pressed(mb_left))\n"
        "            with (Spectator) event_user(7);\n",
        "        if(mouse_check_button_pressed(mb_left) or global.gp_attack_pressed)\n"
        "            with (Spectator) event_user(7);\n",
    ),
    (
        BEGIN_STEP,
        "        if(mouse_check_button_pressed(mb_right))\n"
        "            with (Spectator) event_user(8);\n",
        "        if(mouse_check_button_pressed(mb_right) or global.gp_special_pressed)\n"
        "            with (Spectator) event_user(8);\n",
    ),
    (
        INPUTSTATE,
        "point_direction(" + AIM_CENTER + "mouse_x, mouse_y)",
        "point_direction(" + AIM_CENTER + "gamepad_aim_x(mouse_x), gamepad_aim_y(mouse_y))",
    ),
    (
        INPUTSTATE,
        "point_distance(" + AIM_CENTER + "mouse_x, mouse_y)",
        "point_distance(" + AIM_CENTER + "gamepad_aim_x(mouse_x), gamepad_aim_y(mouse_y))",
    ),
    # Sniper zoom pans the view toward the aim point.
    (
        CHARACTER_END_STEP,
        "relxmouse = min(max(window_views_mouse_get_x()-view_xview[0]",
        "relxmouse = min(max(gamepad_aim_x(window_views_mouse_get_x())-view_xview[0]",
    ),
    (
        CHARACTER_END_STEP,
        "relymouse = min(max(window_views_mouse_get_y()-view_yview[0]",
        "relymouse = min(max(gamepad_aim_y(window_views_mouse_get_y())-view_yview[0]",
    ),
]


# The kill cam assumed an 800x600 view (GG2's 4:3 option): centre and capture
# the current view size instead, so 16:9 and other aspect options line up.
DEATHCAM = "Objects/Overlays/DeathCam.events/"
HALF_VIEW = "view_wview[0]/2", "view_hview[0]/2"
PATCHES += [
    (
        DEATHCAM + "Draw.xml",
        "view_xview+400,view_yview+300,zoom,zoom",
        "view_xview+xsize/2,view_yview+ysize/2,zoom,zoom",
    ),
    *(
        (DEATHCAM + "Alarm 0.xml", f"view_xview={who}.x-400;\n", f"view_xview={who}.x-{HALF_VIEW[0]};\n")
        for who in ("killedby.sentry", "killedby.object")
    ),
    *(
        (DEATHCAM + "Alarm 0.xml", f"view_yview={who}.y-300;\n", f"view_yview={who}.y-{HALF_VIEW[1]};\n")
        for who in ("killedby.sentry", "killedby.object")
    ),
    (
        DEATHCAM + "Alarm 0.xml",
        "view_xview=killedby.lastKnownx-400;\n    view_yview=killedby.lastKnowny-300;",
        f"view_xview=killedby.lastKnownx-{HALF_VIEW[0]};\n    view_yview=killedby.lastKnowny-{HALF_VIEW[1]};",
    ),
    (
        DEATHCAM + "Alarm 0.xml",
        "screen_save_part(tempfile,0,0,800,600);",
        "screen_save_part(tempfile,0,0,view_wview[0],view_hview[0]);",
    ),
    (
        DEATHCAM + "Alarm 0.xml",
        "sprite_add(tempfile,1,0,0,400,300);",
        f"sprite_add(tempfile,1,0,0,{HALF_VIEW[0]},{HALF_VIEW[1]});",
    ),
    (
        DEATHCAM + "Alarm 0.xml",
        "playsound(view_xview[0]+400,view_yview[0]+300,DeathCamSnd);",
        f"playsound(view_xview[0]+{HALF_VIEW[0]},view_yview[0]+{HALF_VIEW[1]},DeathCamSnd);",
    ),
]


def add_code_event(events_dir, filename, category, event_id, code):
    """Write a GmkSplitter event file holding one Code action."""
    events_dir.mkdir(exist_ok=True)
    (events_dir / filename).write_text(
        '<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n'
        f'<event category="{category}" id="{event_id}">\n'
        "  <actions>\n"
        '    <action id="603" library="1">\n'
        "      <!--action name: Code-->\n"
        "      <kind>CODE</kind>\n"
        "      <allowRelative>false</allowRelative>\n"
        "      <question>false</question>\n"
        "      <canApplyTo>true</canApplyTo>\n"
        "      <actionType>CODE</actionType>\n"
        "      <functionName/>\n"
        "      <relative>false</relative>\n"
        "      <not>false</not>\n"
        "      <appliesTo>.self</appliesTo>\n"
        "      <arguments>\n"
        f'        <argument kind="STRING">{html.escape(code, quote=False)}</argument>\n'
        "      </arguments>\n"
        "    </action>\n"
        "  </actions>\n"
        "</event>\n",
        encoding="utf-8",
    )


def apply_patches(out, patches):
    for rel, old, new in patches:
        path = out / rel
        text = path.read_text(encoding="utf-8")
        if text.count(old) != 1:
            sys.exit(f"prebuild: patch for {rel} matched {text.count(old)} times")
        path.write_text(text.replace(old, new), encoding="utf-8")


def drop_scripts(out, names):
    for name in names:
        (path,) = (out / "Scripts").rglob(f"{name}.gml")
        path.unlink()
        listing = path.parent / "_resources.list.xml"
        text = listing.read_text(encoding="utf-8")
        listing.write_text(
            text.replace(f'  <resource name="{name}" type="RESOURCE"/>\n', ""), encoding="utf-8"
        )


def add_script_group(out, group_name, scripts):
    group = out / "Scripts" / group_name
    group.mkdir()
    for name, code in scripts.items():
        (group / f"{name}.gml").write_text(code)
    (group / "_resources.list.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n<resources>\n'
        + "".join(f'  <resource name="{n}" type="RESOURCE"/>\n' for n in scripts)
        + "</resources>\n"
    )
    top = out / "Scripts" / "_resources.list.xml"
    text = top.read_text(encoding="utf-8")
    top.write_text(
        text.replace(
            "<resources>\n",
            f'<resources>\n  <resource name="{group_name}" type="GROUP"/>\n',
            1,
        ),
        encoding="utf-8",
    )


def add_bench(out):
    # Gib benchmark: bench/*.gml, driven from GameServer's Begin and End Step.
    bench = Path(__file__).parent / "bench"
    add_script_group(out, "Bench", {f.stem: f.read_text(encoding="utf-8") for f in sorted(bench.glob("*.gml"))})
    for name, first, last in [("GameServerBeginStep", "bench_begin();\n", ""),
                              ("GameServerEndStep", "", "\nbench_end();\n")]:
        (path,) = (out / "Scripts").rglob(f"{name}.gml")
        path.write_text(first + path.read_text(encoding="utf-8") + last, encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("src", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument(
        "--stub-extensions",
        action="store_true",
        help="add return-0 scripts for native extensions",
    )
    ap.add_argument("--headless", action="store_true", help="build for widgets None")
    ap.add_argument("--android", action="store_true", help="apply ANDROID_PATCHES")
    ap.add_argument(
        "--faucet-src",
        type=Path,
        help="Faucet-Networking-Extension checkout; bind libfaucetnet.<lib-ext>",
    )
    ap.add_argument("--lib-ext", default=".so", help="native library suffix (.dll on Windows)")
    ap.add_argument("--bench", action="store_true", help="add the gib benchmark (bench/*.gml)")
    ap.add_argument(
        "--native-ext",
        type=Path,
        metavar="DIR",
        help="write Faucet/GG2DLL wrappers as an ENIGMA extension into DIR instead "
        "of binding the shared libraries with external_define (needs --faucet-src)",
    )
    args = ap.parse_args()
    helpers = HEADLESS_HELPERS if args.headless else {}

    if args.out.exists():
        shutil.rmtree(args.out)
    shutil.copytree(args.src, args.out)
    apply_source_patches(args.out)

    renames = {name: helper for name, (helper, _) in helpers.items()}
    renames.update({f: "fct_" + f for f in FAUCET})
    rw = Rewriter(renames)

    for f in sorted(args.out.rglob("*.gml")):
        f.write_text(rw.code(f.read_text(encoding="utf-8")), encoding="utf-8")

    def fix_tag(m):
        open_tag, body, close_tag = m.group(1, 2, 3) if m.group(1) else m.group(4, 5, 6)
        return open_tag + html.escape(rw.code(html.unescape(body)), quote=False) + close_tag

    for f in sorted(args.out.rglob("*.xml")):
        if f.name == "Constants.xml":
            continue
        original = f.read_text(encoding="utf-8")
        new = CODE_TAG_RE.sub(fix_tag, original)
        if new != original:
            f.write_text(new, encoding="utf-8")

    apply_patches(args.out, PATCHES)
    if args.android:
        apply_patches(args.out, ANDROID_PATCHES)
        add_script_group(args.out, "AndroidGamepad", ANDROID_SCRIPTS)
        events = args.out / (PLAYER_CONTROL + ".events")
        if (events / "Draw.xml").exists():
            sys.exit("prebuild: PlayerControl already has a Draw event")
        add_code_event(events, "Draw.xml", "DRAW", 0, GAMEPAD_CROSSHAIR_DRAW)
    drop_scripts(args.out, DROP_SCRIPTS)
    add_script_group(args.out, "EnigmaHelpers", dict(helpers.values()) | COMPAT)
    if args.native_ext:
        bindings = native_extension(args.faucet_src, args.native_ext)
        native = set(FAUCET_NAMES) | set(GG2DLL_FUNCS)
    else:
        bindings = gg2dll_scripts(args.lib_ext)
        if args.faucet_src:
            bindings |= faucet_scripts(args.faucet_src, args.lib_ext)
        native = set()
    add_script_group(args.out, "NativeBindings", bindings)
    if args.bench:
        add_bench(args.out)
    if args.stub_extensions:
        stub = "// stub: native extension not built yet\nreturn 0;\n"
        names = [n for n in FAUCET_NAMES if n not in bindings and n not in native]
        names += OTHER_EXTENSIONS
        stubs = dict.fromkeys(names, stub) | STUB_OVERRIDES
        add_script_group(args.out, "ExtensionStubs", stubs)


if __name__ == "__main__":
    main()
