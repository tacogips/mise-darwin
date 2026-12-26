function sftp-mount --description 'Mount an SFTP directory with rclone nfsmount using settings from Kinko'
    argparse h/help f/foreground 'p/profile=' 'm/mountpoint=' -- $argv
    or return 2

    if set -q _flag_help
        echo "Usage: sftp-mount [-p PROFILE] [-m MOUNTPOINT] [-f] [-- RCLONE_ARGS...]"
        echo
        echo "Reads connection settings from Kinko and mounts the remote directory"
        echo "through 'rclone nfsmount'. Store the keys in Kinko, for example:"
        echo
        echo "  kinko set-key SFTP_MOUNT_HOST --shared         (required)"
        echo "  kinko set-key SFTP_MOUNT_USER --shared         (required)"
        echo "  kinko set-key SFTP_MOUNT_REMOTE_PATH --shared  (optional, default remote home)"
        echo "  kinko set-key SFTP_MOUNT_PORT --shared         (optional, default 22)"
        echo "  kinko set-key SFTP_MOUNT_KEY_FILE --shared     (optional, e.g. ~/.ssh/id_ed25519)"
        echo "  kinko set-key SFTP_MOUNT_PASSWORD --shared     (optional, password authentication)"
        echo "  kinko set-key SFTP_MOUNT_LOCAL_PATH --shared   (optional, default ~/remote)"
        echo
        echo "Without a key file or password, rclone uses ssh-agent. The host key must"
        echo "already be in ~/.ssh/known_hosts (connect once with ssh to add it)."
        echo
        echo "  -p, --profile     Kinko profile, for keeping several servers apart"
        echo "  -m, --mountpoint  Local mount point (overrides SFTP_MOUNT_LOCAL_PATH)"
        echo "  -f, --foreground  Run rclone in the foreground instead of as a daemon"
        echo
        echo "Unmount with 'sftp-umount'."
        return 0
    end

    for cmd in kinko rclone
        if not type -q $cmd
            echo "Error: $cmd is not installed." >&2
            return 1
        end
    end
    if not test -f ~/.ssh/known_hosts
        echo "Error: ~/.ssh/known_hosts is missing. Connect once with ssh to record the host key." >&2
        return 1
    end

    set -l kinko_args
    if set -q _flag_profile
        set kinko_args --profile $_flag_profile
    end

    set -l available (__sftp-mount-kinko-keys $kinko_args)
    set -l keys
    for key in SFTP_MOUNT_HOST SFTP_MOUNT_USER
        if not contains -- $key $available
            echo "Error: $key is not set in Kinko. Run 'sftp-mount --help'." >&2
            return 1
        end
        set -a keys $key
    end
    for key in SFTP_MOUNT_REMOTE_PATH SFTP_MOUNT_PORT SFTP_MOUNT_KEY_FILE SFTP_MOUNT_PASSWORD SFTP_MOUNT_LOCAL_PATH
        if contains -- $key $available
            set -a keys $key
        end
    end

    set -l mode --daemon
    if set -q _flag_foreground
        set mode
    end

    # The child shell receives the secrets only through the Kinko-injected
    # environment, and passes them to rclone as RCLONE_SFTP_* variables so that
    # nothing sensitive appears in the process argument list.
    set -l script '
        function __expand_home
            string replace -r "^~(?=/|\$)" $HOME -- $argv[1]
        end

        set -l mountpoint $argv[1]
        set -l mode $argv[2]
        set -e argv[1..2]
        test -z "$mode"; and set mode
        if test -z "$mountpoint"
            set mountpoint ~/remote
            if set -q SFTP_MOUNT_LOCAL_PATH; and test -n "$SFTP_MOUNT_LOCAL_PATH"
                set mountpoint (__expand_home $SFTP_MOUNT_LOCAL_PATH)
            end
        end

        if mount | string match -q -- "* on $mountpoint (*"
            echo "Already mounted: $mountpoint" >&2
            exit 1
        end
        mkdir -p $mountpoint; or exit 1

        set -x RCLONE_SFTP_HOST $SFTP_MOUNT_HOST
        set -x RCLONE_SFTP_USER $SFTP_MOUNT_USER
        set -x RCLONE_SFTP_PORT 22
        if set -q SFTP_MOUNT_PORT; and test -n "$SFTP_MOUNT_PORT"
            set RCLONE_SFTP_PORT $SFTP_MOUNT_PORT
        end
        set -x RCLONE_SFTP_KNOWN_HOSTS_FILE ~/.ssh/known_hosts
        # Servers such as SFTPGo often deny SETSTAT time changes; without this,
        # every upload from the VFS cache fails after the data is transferred.
        set -x RCLONE_SFTP_SET_MODTIME false
        if set -q SFTP_MOUNT_KEY_FILE; and test -n "$SFTP_MOUNT_KEY_FILE"
            set -x RCLONE_SFTP_KEY_FILE (__expand_home $SFTP_MOUNT_KEY_FILE)
        end
        if set -q SFTP_MOUNT_PASSWORD; and test -n "$SFTP_MOUNT_PASSWORD"
            set -x RCLONE_SFTP_PASS (printf "%s" $SFTP_MOUNT_PASSWORD | rclone obscure -)
            or exit 1
        end
        set -l remote ":sftp:$SFTP_MOUNT_REMOTE_PATH"
        set -e SFTP_MOUNT_PASSWORD

        rclone nfsmount $remote $mountpoint --vfs-cache-mode full $mode $argv
        or exit $status
        if test -n "$mode"
            echo "Mounted $SFTP_MOUNT_USER@$SFTP_MOUNT_HOST:$SFTP_MOUNT_REMOTE_PATH on $mountpoint"
            test -z "$SFTP_MOUNT_REMOTE_PATH"; and echo "(remote path: login home directory)"
        end
    '

    kinko $kinko_args exec --force --env (string join , -- $keys) -- \
        fish --no-config -c $script "$_flag_mountpoint" "$mode" $argv
end
