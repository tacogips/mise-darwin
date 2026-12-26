function sftp-umount --description 'Unmount a directory mounted by sftp-mount'
    argparse h/help 'p/profile=' -- $argv
    or return 2

    if set -q _flag_help
        echo "Usage: sftp-umount [-p PROFILE] [MOUNTPOINT]"
        echo
        echo "Defaults to SFTP_MOUNT_LOCAL_PATH from Kinko, then ~/remote."
        return 0
    end

    set -l mountpoint $argv[1]
    if test -z "$mountpoint"
        set mountpoint ~/remote
        set -l kinko_args
        if set -q _flag_profile
            set kinko_args --profile $_flag_profile
        end
        if type -q kinko; and contains -- SFTP_MOUNT_LOCAL_PATH (__sftp-mount-kinko-keys $kinko_args)
            set -l stored (kinko $kinko_args exec --force --env SFTP_MOUNT_LOCAL_PATH -- \
                fish --no-config -c 'printf "%s\n" $SFTP_MOUNT_LOCAL_PATH')
            if test -n "$stored"
                set mountpoint (string replace -r '^~(?=/|$)' $HOME -- $stored)
            end
        end
    end

    if not mount | string match -q -- "* on $mountpoint (*"
        echo "Not mounted: $mountpoint" >&2
        return 1
    end

    # Unmounting the NFS share makes the rclone daemon exit on its own.
    umount $mountpoint
    or diskutil unmount $mountpoint
end
