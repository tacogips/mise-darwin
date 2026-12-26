function __sftp-mount-kinko-keys --description 'List SFTP_MOUNT_* key names visible to Kinko without revealing values'
    # kinko show prints redacted KEY=******** lines; keep only the key names.
    kinko $argv show --force 2>/dev/null \
        | string match -r '^SFTP_MOUNT_[A-Z0-9_]+(?==)'
end
