#!/usr/bin/env python3
import glob
import os
import re


def extend_susfs_155_for_sidex():
    # 1. Добавляем недостающие константы команд (1.5.7+) в include/linux/susfs_def.h от 1.5.5
    with open("include/linux/susfs_def.h", "r", encoding="utf-8") as f:
        sus_def = f.read()

    extra_cmds = [
        ("CMD_SUSFS_ADD_SUS_PATH_LOOP", "0x55553"),
        ("CMD_SUSFS_SET_ANDROID_DATA_ROOT_PATH", "0x55551"),
        ("CMD_SUSFS_SET_SDCARD_ROOT_PATH", "0x55552"),
        ("CMD_SUSFS_HIDE_SUS_MNTS_FOR_ALL_PROCS", "0x55561"),
        ("CMD_SUSFS_UMOUNT_FOR_ZYGOTE_ISO_SERVICE", "0x55562"),
        ("CMD_SUSFS_ENABLE_AVC_LOG_SPOOFING", "0x60010"),
    ]
    add_defs = [f"#define {k} {v}" for k, v in extra_cmds if k not in sus_def]
    if add_defs:
        idx = sus_def.rfind("#endif")
        if idx != -1:
            sus_def = sus_def[:idx] + "\n" + "\n".join(add_defs) + "\n" + sus_def[idx:]
        else:
            sus_def += "\n" + "\n".join(add_defs) + "\n"
        with open("include/linux/susfs_def.h", "w", encoding="utf-8") as f:
            f.write(sus_def)

    # 2. Добавляем объявления функций-прослоек в include/linux/susfs.h
    with open("include/linux/susfs.h", "r", encoding="utf-8") as f:
        sus_h = f.read()

    decls = [
        "bool susfs_is_current_non_root_user_app_proc(void);",
        "void susfs_set_current_non_root_user_app_proc(bool is_non_root_user_app_proc);",
        "void susfs_set_avc_log_spoofing(void __user **user_info);",
        "void susfs_hide_sus_mnts_for_all_procs(void __user **user_info);",
        "void susfs_set_i_state_on_external_dir(void __user **user_info);",
        "void susfs_add_sus_path_loop(void __user **user_info);",
        "void susfs_run_sus_path_loop(uid_t uid);",
        "void susfs_get_enabled_features(void __user **user_info);",
    ]
    missing_decls = [d for d in decls if d.split("(")[0].split()[-1] not in sus_h]
    if missing_decls:
        idx = sus_h.rfind("#endif")
        block = "\n/* Compatibility shims for sidex15/KernelSU-Next */\n" + "\n".join(missing_decls) + "\n"
        if idx != -1:
            sus_h = sus_h[:idx] + block + sus_h[idx:]
        else:
            sus_h += block
        with open("include/linux/susfs.h", "w", encoding="utf-8") as f:
            f.write(sus_h)

    # 3. Добавляем реализацию недостающих символов в fs/susfs.c (на базе существующих в 1.5.5 функций)
    with open("fs/susfs.c", "r", encoding="utf-8") as f:
        sus_c = f.read()

    shims = [
        (
            "susfs_is_current_non_root_user_app_proc",
            "bool susfs_is_current_non_root_user_app_proc(void)\n{\n\treturn unlikely(current->susfs_task_state & TASK_STRUCT_NON_ROOT_USER_APP_PROC);\n}\n",
        ),
        (
            "susfs_set_current_non_root_user_app_proc",
            "void susfs_set_current_non_root_user_app_proc(bool is_non_root_user_app_proc)\n{\n\tif (is_non_root_user_app_proc)\n\t\tcurrent->susfs_task_state |= TASK_STRUCT_NON_ROOT_USER_APP_PROC;\n\telse\n\t\tcurrent->susfs_task_state &= ~TASK_STRUCT_NON_ROOT_USER_APP_PROC;\n}\n",
        ),
        (
            "susfs_set_avc_log_spoofing",
            "void susfs_set_avc_log_spoofing(void __user **user_info)\n{\n}\n",
        ),
        (
            "susfs_hide_sus_mnts_for_all_procs",
            "void susfs_hide_sus_mnts_for_all_procs(void __user **user_info)\n{\n}\n",
        ),
        (
            "susfs_set_i_state_on_external_dir",
            "void susfs_set_i_state_on_external_dir(void __user **user_info)\n{\n}\n",
        ),
        (
            "susfs_add_sus_path_loop",
            "void susfs_add_sus_path_loop(void __user **user_info)\n{\n#ifdef CONFIG_KSU_SUSFS_SUS_PATH\n\tsusfs_add_sus_path(user_info);\n#endif\n}\n",
        ),
        (
            "susfs_run_sus_path_loop",
            "void susfs_run_sus_path_loop(uid_t uid)\n{\n}\n",
        ),
        (
            "susfs_get_enabled_features",
            "void susfs_get_enabled_features(void __user **user_info)\n{\n}\n",
        ),
    ]

    added_funcs = [code for sym, code in shims if sym not in sus_c]
    if added_funcs:
        sus_c += "\n/* Compatibility shims for sidex15/KernelSU-Next */\n" + "\n".join(added_funcs)
        with open("fs/susfs.c", "w", encoding="utf-8") as f:
            f.write(sus_c)

    print("Extended SUSFS 1.5.5 with sidex15/KernelSU-Next compatibility shims!")


def ensure_ksu_try_umount():
    ksu_files = glob.glob("KernelSU-Next/kernel/**/*.c", recursive=True)
    for path in ksu_files:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            txt = f.read()
        if "void ksu_try_umount(" in txt or "int ksu_try_umount(" in txt:
            return

    core_hook_path = "KernelSU-Next/kernel/core_hook.c"
    with open(core_hook_path, "r", encoding="utf-8") as f:
        ch = f.read()

    if "susfs_try_umount_all" in ch:
        stub = (
            "\nvoid ksu_try_umount(const char *mnt, bool check_mnt, int flags, uid_t uid)\n"
            "{\n"
            "#ifdef CONFIG_KSU_SUSFS_TRY_UMOUNT\n"
            "\tsusfs_try_umount_all(uid);\n"
            "#endif\n"
            "}\n"
        )
    else:
        stub = (
            "\nvoid ksu_try_umount(const char *mnt, bool check_mnt, int flags, uid_t uid)\n"
            "{\n"
            "}\n"
        )

    ch += stub
    with open(core_hook_path, "w", encoding="utf-8") as f:
        f.write(ch)
    print("Added ksu_try_umount wrapper to KernelSU-Next/kernel/core_hook.c")


def patch_namespace():
    with open("fs/namespace.c", "r", encoding="utf-8") as f:
        content = f.read()

    m1 = re.search(r"([ \t]*)mnt\s*=\s*alloc_vfsmnt\(([^;]+)\);", content)
    assert m1, "alloc_vfsmnt in vfs_kern_mount not found"
    indent1, arg1 = m1.group(1), m1.group(2)
    rep1 = (
        "#ifdef CONFIG_KSU_SUSFS_SUS_MOUNT\n"
        f"{indent1}if (unlikely(susfs_is_current_ksu_domain())) {{\n"
        f"{indent1}\tmnt = alloc_vfsmnt({arg1}, true, 0);\n"
        f"{indent1}\tgoto bypass_orig_flow;\n"
        f"{indent1}}}\n"
        f"{indent1}mnt = alloc_vfsmnt({arg1}, false, 0);\n"
        "bypass_orig_flow:\n"
        "#else\n"
        f"{indent1}mnt = alloc_vfsmnt({arg1});\n"
        "#endif"
    )
    content = content[: m1.start()] + rep1 + content[m1.end() :]

    offset = m1.start() + len(rep1)
    m2 = re.search(r"([ \t]*)mnt\s*=\s*alloc_vfsmnt\(([^;]+)\);", content[offset:])
    assert m2, "alloc_vfsmnt in clone_mnt not found"
    indent2, arg2 = m2.group(1), m2.group(2)
    rep2 = (
        "#ifdef CONFIG_KSU_SUSFS_SUS_MOUNT\n"
        f"{indent2}bool is_current_ksu_domain = susfs_is_current_ksu_domain();\n"
        f"{indent2}bool is_current_zygote_domain = susfs_is_current_zygote_domain();\n\n"
        f"{indent2}if (unlikely(is_current_ksu_domain)) {{\n"
        f"{indent2}\tif (!(flag & CL_COPY_MNT_NS)) {{\n"
        f"{indent2}\t\tmnt = alloc_vfsmnt({arg2}, true, 0);\n"
        f"{indent2}\t\tgoto bypass_orig_flow;\n"
        f"{indent2}\t}}\n"
        f"{indent2}\tmnt = alloc_vfsmnt({arg2}, true, old->mnt_id);\n"
        f"{indent2}\tif (mnt) {{\n"
        f"{indent2}\t\tmnt->mnt.susfs_mnt_id_backup = DEFAULT_SUS_MNT_ID_FOR_KSU_PROC_UNSHARE;\n"
        f"{indent2}\t}}\n"
        f"{indent2}\tgoto bypass_orig_flow;\n"
        f"{indent2}}}\n"
        f"{indent2}if (likely(is_current_zygote_domain) && (old->mnt_id >= DEFAULT_SUS_MNT_ID)) {{\n"
        f"{indent2}\tmnt = alloc_vfsmnt({arg2}, true, 0);\n"
        f"{indent2}\tgoto bypass_orig_flow;\n"
        f"{indent2}}}\n"
        f"{indent2}if ((flag & CL_COPY_MNT_NS) && (old->mnt_id >= DEFAULT_SUS_MNT_ID)) {{\n"
        f"{indent2}\tmnt = alloc_vfsmnt({arg2}, true, 0);\n"
        f"{indent2}\tgoto bypass_orig_flow;\n"
        f"{indent2}}}\n"
        f"{indent2}mnt = alloc_vfsmnt({arg2}, false, 0);\n"
        "bypass_orig_flow:\n"
        "#else\n"
        f"{indent2}mnt = alloc_vfsmnt({arg2});\n"
        "#endif"
    )
    content = content[: offset + m2.start()] + rep2 + content[offset + m2.end() :]

    with open("fs/namespace.c", "w", encoding="utf-8") as f:
        f.write(content)
    print(f"Successfully patched fs/namespace.c (arg1={arg1}, arg2={arg2})!")


def patch_seccomp():
    with open("include/linux/seccomp.h", "r", encoding="utf-8") as f:
        sec_h = f.read()

    if "filter_count" not in sec_h:
        sec_h = sec_h.replace(
            "struct seccomp_filter *filter;",
            "struct seccomp_filter *filter;\n\tatomic_t filter_count;",
            1,
        )
        with open("include/linux/seccomp.h", "w", encoding="utf-8") as f:
            f.write(sec_h)
        print("Patched struct seccomp with filter_count in include/linux/seccomp.h")


def insert_hook(filepath, search_pattern, hook_code, header_code):
    with open(filepath, "r", encoding="utf-8") as f:
        text = f.read()

    inc_pos = text.rfind("#include")
    if inc_pos != -1:
        line_end = text.find("\n", inc_pos)
        text = text[: line_end + 1] + header_code + "\n" + text[line_end + 1 :]

    assert search_pattern in text, f"Pattern not found in {filepath}: {search_pattern}"
    text = text.replace(search_pattern, hook_code + "\n" + search_pattern, 1)

    with open(filepath, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"Injected KSU hook into {filepath}")


def inject_ksu_hooks():
    kbuild_path = (
        "KernelSU-Next/kernel/Kbuild"
        if os.path.exists("KernelSU-Next/kernel/Kbuild")
        else "KernelSU-Next/kernel/Makefile"
    )
    kbuild_txt = open(kbuild_path, encoding="utf-8").read() if os.path.exists(kbuild_path) else ""
    sc_txt = (
        open("KernelSU-Next/kernel/supercall/supercall.c", encoding="utf-8").read()
        if os.path.exists("KernelSU-Next/kernel/supercall/supercall.c")
        else ""
    )

    if "ksu_handle_sys_reboot" in kbuild_txt or "ksu_handle_sys_reboot" in sc_txt:
        insert_hook(
            "kernel/reboot.c",
            "if ((cmd == LINUX_REBOOT_CMD_POWER_OFF) && !pm_power_off)",
            "#ifdef CONFIG_KSU\n\tksu_handle_sys_reboot(magic1, magic2, cmd, &arg);\n#endif",
            "#ifdef CONFIG_KSU\nextern int ksu_handle_sys_reboot(int magic1, int magic2, unsigned int cmd, void __user **arg);\n#endif",
        )

    insert_hook(
        "fs/exec.c",
        "return do_execveat_common(fd, filename, argv, envp, flags);",
        "#ifdef CONFIG_KSU\n\tif (unlikely(ksu_execveat_hook))\n\t\tksu_handle_execveat(&fd, &filename, &argv, &envp, &flags);\n\telse\n\t\tksu_handle_execveat_sucompat(&fd, &filename, &argv, &envp, &flags);\n#endif",
        "#ifdef CONFIG_KSU\nextern bool ksu_execveat_hook __read_mostly;\nextern int ksu_handle_execveat(int *fd, struct filename **filename_ptr, void *argv, void *envp, int *flags);\nextern int ksu_handle_execveat_sucompat(int *fd, struct filename **filename_ptr, void *argv, void *envp, int *flags);\n#endif",
    )

    insert_hook(
        "fs/open.c",
        "if (mode & ~S_IRWXO)",
        "#ifdef CONFIG_KSU\n\tksu_handle_faccessat(&dfd, &filename, &mode, NULL);\n#endif",
        "#ifdef CONFIG_KSU\nextern int ksu_handle_faccessat(int *dfd, const char __user **filename_user, int *mode, int *flags);\n#endif",
    )

    insert_hook(
        "fs/read_write.c",
        "if (!(file->f_mode & FMODE_READ))",
        "#ifdef CONFIG_KSU\n\tif (unlikely(ksu_vfs_read_hook))\n\t\tksu_handle_vfs_read(&file, &buf, &count, &pos);\n#endif",
        "#ifdef CONFIG_KSU\nextern bool ksu_vfs_read_hook __read_mostly;\nextern int ksu_handle_vfs_read(struct file **file_ptr, char __user **buf_ptr, size_t *count_ptr, loff_t **pos);\n#endif",
    )

    insert_hook(
        "fs/stat.c",
        "if ((flags & ~(AT_SYMLINK_NOFOLLOW | AT_NO_AUTOMOUNT |",
        "#ifdef CONFIG_KSU\n\tksu_handle_stat(&dfd, &filename, &flags);\n#endif",
        "#ifdef CONFIG_KSU\nextern int ksu_handle_stat(int *dfd, const char __user **filename_user, int *flags);\n#endif",
    )

    insert_hook(
        "drivers/input/input.c",
        "if (is_event_supported(type, dev->evbit, EV_MAX)) {",
        "#ifdef CONFIG_KSU\n\tif (unlikely(ksu_input_hook))\n\t\tksu_handle_input_handle_event(&type, &code, &value);\n#endif",
        "#ifdef CONFIG_KSU\nextern bool ksu_input_hook __read_mostly;\nextern int ksu_handle_input_handle_event(unsigned int *type, unsigned int *code, int *value);\n#endif",
    )


def main():
    extend_susfs_155_for_sidex()
    ensure_ksu_try_umount()
    patch_namespace()
    patch_seccomp()
    inject_ksu_hooks()


if __name__ == "__main__":
    main()
