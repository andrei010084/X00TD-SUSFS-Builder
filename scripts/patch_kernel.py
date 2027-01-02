#!/usr/bin/env python3
import glob
import os
import re


def sync_susfs_def_for_419():
    with open("include/linux/susfs_def.h", "r", encoding="utf-8") as f:
        sus_def = f.read()

    # Ветка gki-android12-5.10 использует SUSFS v2.4.0, где старые битовые маски v1.5.x заменены или удалены.
    # Восстанавливаем константы v1.5.x, которые ожидают патчи ядра 4.19 (fs/notify/fdinfo.c и др.)
    legacy_defines = [
        ("TASK_STRUCT_NON_ROOT_USER_APP_PROC", "BIT(24)"),
        ("INODE_STATE_SUS_PATH", "BIT(24)"),
        ("INODE_STATE_SUS_MOUNT", "BIT(25)"),
        ("INODE_STATE_SUS_KSTAT", "BIT(26)"),
        ("INODE_STATE_OPEN_REDIRECT", "BIT(27)"),
    ]

    additions = []
    for name, val in legacy_defines:
        if name not in sus_def:
            additions.append(f"#define {name} {val}")

    if additions:
        if "#endif" in sus_def:
            idx = sus_def.rfind("#endif")
            sus_def = sus_def[:idx] + "\n" + "\n".join(additions) + "\n" + sus_def[idx:]
        else:
            sus_def += "\n" + "\n".join(additions) + "\n"
        with open("include/linux/susfs_def.h", "w", encoding="utf-8") as f:
            f.write(sus_def)
        print("Restored v1.5.x compatibility defines in include/linux/susfs_def.h")


def adapt_susfs_for_419():
    with open("fs/susfs.c", "r", encoding="utf-8") as f:
        code = f.read()

    if "ksys_umount" in code:
        code = code.replace(
            "extern int ksys_umount(char __user *name, int flags);",
            "extern int path_umount(struct path *path, int flags);",
        )
        code = re.sub(
            r"ksys_umount\s*\(\s*([^,]+)\s*,\s*([^)]+)\s*\)",
            r"({ struct path __p; int __r = kern_path(\1, 0, &__p); if (!__r) { __r = path_umount(&__p, \2); path_put(&__p); } __r; })",
            code,
        )

    # Если в susfs.c из v2.4.0 отсутствует susfs_try_umount (используется в fs/namespace.c от 1.5.5), добавляем обертку
    if "susfs_try_umount(" not in code:
        wrapper = (
            "\n#ifdef CONFIG_KSU_SUSFS_TRY_UMOUNT\n"
            "extern void ksu_try_umount(const char *mnt, bool check_mnt, int flags, uid_t uid);\n"
            "void susfs_try_umount(uid_t target_uid)\n"
            "{\n"
            "\tksu_try_umount(\"\", false, 0, target_uid);\n"
            "}\n"
            "#endif\n"
        )
        code += wrapper

    with open("fs/susfs.c", "w", encoding="utf-8") as f:
        f.write(code)
    print("Adapted fs/susfs.c for Linux 4.19!")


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
    sync_susfs_def_for_419()
    adapt_susfs_for_419()
    ensure_ksu_try_umount()
    patch_namespace()
    patch_seccomp()
    inject_ksu_hooks()


if __name__ == "__main__":
    main()
