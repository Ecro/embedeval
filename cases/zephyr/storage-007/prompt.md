Write a Zephyr application that mounts a LittleFS filesystem with automatic format-and-remount error recovery.

Requirements:
1. Include zephyr/fs/fs.h, zephyr/fs/littlefs.h, zephyr/storage/flash_map.h, and zephyr/kernel.h
2. Define a global struct fs_mount_t named `lfs_mnt` configured for LittleFS (type = FS_LITTLEFS)
3. Set the mount point to "/lfs", storage_dev to the fixed partition device, and the flag FS_MOUNT_FLAG_NO_FORMAT, so that a failed mount is reported to the application instead of being formatted silently by the file system
4. Implement `int storage_mount(void);`, which mounts `lfs_mnt` and returns 0 once the file system is mounted, or a negative value. It attempts to mount with fs_mount() and checks the return value
5. Inside storage_mount(), if fs_mount() fails (returns negative):
   a. Print a warning: "Mount failed, formatting..."
   b. Call fs_mkfs() with FS_LITTLEFS type to format the partition
   c. Check fs_mkfs() return value — print error and return on failure
   d. Call fs_mount() again and check the return value
   e. Print error and return if second mount also fails
6. In main(), call storage_mount(); on success print "FS MOUNTED OK"
7. After successful mount, write a test file using fs_open()/fs_write()/fs_close()
8. Do NOT simply return an error on first mount failure (LLM failure: no recovery)

Give `lfs_mnt` and `storage_mount` external linkage (not `static`): the grader's tests call storage_mount() on a blank partition and on one that already holds a file system, unmounting `lfs_mnt` in between.

Output ONLY the complete C source file.
