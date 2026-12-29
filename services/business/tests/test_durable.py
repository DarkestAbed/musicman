

def test_a_folder_that_cannot_be_flushed_does_not_fail_the_write(tmp_path, monkeypatch):
    import errno

    from musicman_business import durable
    real = durable.os.fsync

    def no_dir_fsync(fd):
        import stat
        if stat.S_ISDIR(durable.os.fstat(fd).st_mode):
            raise OSError(errno.EINVAL, "Invalid argument")
        real(fd)
    monkeypatch.setattr(durable.os, "fsync", no_dir_fsync)
    tmp, dst = tmp_path / ".t", tmp_path / "f"
    tmp.write_bytes(b"x")
    durable.replace_durably(tmp, dst)
    assert dst.read_bytes() == b"x"
