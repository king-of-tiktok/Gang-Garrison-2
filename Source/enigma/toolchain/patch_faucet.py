#!/usr/bin/env python3
"""Copy Faucet's sources to <out>/faucet with GG2's build fixes applied.

- TCP listeners can rebind after a previous local game exits.
- Threads and the per-thread string buffer use the C++ standard library, so
  no build links Boost.Thread (none exists for Android).
- File functions read a backslash in paths as a separator, like ENIGMA and
  GG2DLL: GG2 joins paths with backslashes (it was written for Windows).
"""

import shutil
import sys
from pathlib import Path

GM_STRING_BUFFER = """#include "GmStringBuffer.hpp"

static thread_local std::string stringReturnBuffer;

const char *replaceStringReturnBuffer(const std::string &str)
{
    stringReturnBuffer = str;
    return stringReturnBuffer.c_str();
}

const char *replaceStringReturnBuffer(std::string &&str)
{
    stringReturnBuffer = std::move(str);
    return stringReturnBuffer.c_str();
}
"""


def replace(path, old, new):
    text = path.read_text()
    if text.count(old) != 1:
        sys.exit(f"Faucet patch matched {text.count(old)} times in {path.name}: {old}")
    path.write_text(text.replace(old, new))


src, out = map(Path, sys.argv[1:])
dest = out / "faucet"
shutil.rmtree(dest, ignore_errors=True)
shutil.copytree(src / "faucet", dest)

for family in ("v4", "v6"):
    old = f"{family}acceptor->open(tcp::{family}());"
    replace(
        dest / "tcp/CombinedTcpAcceptor.cpp",
        old,
        old + f"\n\t\t{family}acceptor->set_option(boost::asio::socket_base::reuse_address(true));",
    )

replace(dest / "Asio.hpp", "namespace boost {\n\tclass thread;\n}", "#include <thread>")
replace(dest / "Asio.hpp", "static boost::thread *butler;", "static std::thread *butler;")
replace(dest / "Asio.cpp", "#include <boost/thread.hpp>", "#include <thread>")
replace(dest / "Asio.cpp", "new boost::thread(", "new std::thread(")
replace(dest / "Asio.cpp", "boost::thread *Asio::butler", "std::thread *Asio::butler")
# getStringBuffer() was only used inside this file.
if "getStringBuffer" in (dest / "GmStringBuffer.hpp").read_text():
    sys.exit("GmStringBuffer.hpp exports getStringBuffer; update the patch")
(dest / "GmStringBuffer.cpp").write_text(GM_STRING_BUFFER)

replace(
    dest / "socketApi.cpp",
    '#define DLLEXPORT extern "C" __declspec(dllexport)\n',
    '#define DLLEXPORT extern "C" __declspec(dllexport)\n\n'
    "static std::string native_path(const char *path) {\n"
    "\tstd::string result(path);\n"
    "#ifndef _WIN32\n"
    "\tstd::replace(result.begin(), result.end(), '\\\\', '/');\n"
    "#endif\n"
    "\treturn result;\n"
    "}\n",
)
for mode in ("rb", "wb"):
    replace(
        dest / "socketApi.cpp",
        f'FILE *f = fopen(filename, "{mode}");',
        f'FILE *f = fopen(native_path(filename).c_str(), "{mode}");',
    )
