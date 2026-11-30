# Ghidra Headless post-script: export decompiled C pseudocode for non-thunk functions.
# Invoked by ctf-decompile via:
#   analyzeHeadless <proj_dir> <proj_name> -import <bin> -postScript ghidra_export.py <out_c_path> -deleteProject
#
# Runs inside Ghidra's Jython runtime (Python 2.7 compatible syntax).

import os
import sys

MAX_FUNCTIONS = 250
MAX_BYTES = 2 * 1024 * 1024


def export_decompiled(out_path):
    from ghidra.app.decompiler import DecompInterface
    from ghidra.util.task import ConsoleTaskMonitor

    monitor = ConsoleTaskMonitor()
    ifc = DecompInterface()
    ifc.openProgram(currentProgram)

    fm = currentProgram.getFunctionManager()
    funcs = list(fm.getFunctions(True))
    written_funcs = 0
    total_bytes = 0

    with open(out_path, "w") as sink:
        sink.write("/* Decompiled by Ghidra Headless: %s (%d functions) */\n\n" % (currentProgram.getName(), len(funcs)))
        for func in funcs:
            if written_funcs >= MAX_FUNCTIONS or total_bytes >= MAX_BYTES:
                sink.write("\n/* [truncated: limit reached] */\n")
                break
            if func.isThunk() or func.isExternal():
                continue
            try:
                res = ifc.decompileFunction(func, 15, monitor)
                if not res or not res.decompileCompleted():
                    continue
                decomp = res.getDecompiledFunction()
                if decomp is None:
                    continue
                c_code = decomp.getC()
                if not c_code:
                    continue
                block = "/* === %s @ %s === */\n%s\n\n" % (func.getName(), func.getEntryPoint(), c_code)
                encoded = block.encode("utf-8", "replace") if hasattr(block, "encode") else block
                sink.write(block)
                total_bytes += len(encoded)
                written_funcs += 1
            except Exception:
                continue


if __name__ == "__main__" or "getScriptArgs" in globals():
    if "getScriptArgs" in globals():
        args = getScriptArgs()
        target = args[0] if len(args) > 0 else os.path.join(os.getcwd(), "decompiled.c")
        export_decompiled(target)
