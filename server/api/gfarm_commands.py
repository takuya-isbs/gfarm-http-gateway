"""Gfarm CLI command wrappers, output parsers, and error classification."""

import asyncio
import contextlib
import os
import posixpath
import re
import subprocess
import time
from collections import deque
from collections.abc import AsyncGenerator
from datetime import datetime
from typing import Any, Literal

from loguru import logger
from pydantic import BaseModel

DEFAULT_RECURSIVE_MAX_DEPTH = 10
DEFAULT_TARTMP = "/tmp/gfarm-http-gateway/tartmp"

LOG_USERNAME_KEY = "_GFARM_HTTP_USERNAME"
LOG_CLIENT_IP_KEY = "_GFARM_HTTP_CLIENT_IP"


def get_user_from_env(env: Any) -> Any:
    return env.get(LOG_USERNAME_KEY, "UNKNOWN_USER")


def get_client_ip_from_env(env: Any) -> Any:
    return env.get(LOG_CLIENT_IP_KEY, "NO_CLIENT_IP")


def log_operation(env: Any, method: Any, apiname: Any, opname: Any, args: Any) -> None:
    user = get_user_from_env(env)
    ipaddr = get_client_ip_from_env(env)
    logger.opt(depth=1).info(
        f"{ipaddr}:0 user={user}, cmd={method}:{apiname}:{opname}, " +
        f"args={str(args)}")


def keyval(s: Any) -> Any:
    # s: "  Key1: Val1..."
    # return -> Any: "Key1", "Val1..."
    kv = s.split(":", 1)
    if len(kv) == 2:
        key, val = kv
        key = key.strip()
        val = val.strip()
    else:
        key = None
        val = None
    return key, val


def timestamp_to_unix(timestamp_str: Any) -> Any:
    try:
        dt_object = datetime.strptime(timestamp_str, "%Y-%m-%d %H:%M:%S.%f %z")
        unix_timestamp = dt_object.timestamp()
        return unix_timestamp
    except ValueError as e:
        logger.error("Invalid timestamp format: " + str(e))
        return None


class UpdateStat(BaseModel):
    Mode: str | None = None

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "Mode": "1777",
                }
            ]
        }
    }


class Stat(BaseModel):
    File: str | None = None
    Filetype: str | None = None
    Size: int | None = None
    Uid: str | None = None
    Gid: str | None = None
    Mode: str | None = None
    Gen: int | None = None
    Inode: int | None = None
    Ncopy: int | None = None
    Links: int | None = None
    AccessSeconds: int | None = None
    AccessNanos: int | None = None
    Access: str | None = None
    ModifySeconds: int | None = None
    ModifyNanos: int | None = None
    Modify: str | None = None
    ChangeSeconds: int | None = None
    ChangeNanos: int | None = None
    Change: str | None = None
    MetadataHost: str | None = None
    MetadataPort: str | None = None
    MetadataUser: str | None = None

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "File": "/tmp",
                    "Filetype": "directory",
                    "Size": 0,
                    "Uid": "user1",
                    "Gid": "gfarmadm",
                    "Mode": "1777",
                    "Gen": 0,
                    "Inode": 3,
                    "Ncopy": 1,
                    "Links": 2,
                    "AccessSeconds": 1739212053,
                    "AccessNanos": 191688000,
                    "Access": "2025-02-10 18:27:33.191688 +0000",
                    "ModifySeconds": 1739212051,
                    "ModifyNanos": 71120000,
                    "Modify": "2025-02-10 18:27:31.071120 +0000",
                    "ChangeSeconds": 1739178909,
                    "ChangeNanos": 400000000,
                    "Change": "2025-02-10 18:15:09.400000 +0900",
                    "MetadataHost": "gfmd1",
                    "MetadataPort": "601",
                    "MetadataUser": "user1"
                }
            ]
        }
    }


def parse_gfstat(file_info_str: Any) -> Any:
    file_info = {}
    lines = file_info_str.splitlines()
    for line in lines:
        line = line.strip()
        if not line:
            continue
        key, value = keyval(line)
        if key == "File":
            value = value.strip('"')
        elif key == "Size":
            # Size: 0             Filetype: directory
            value, ftype = value.split(" ", 1)
            value = int(value)
            # Filetype: directory
            ftype_key, ftype_val = keyval(ftype)
            file_info[ftype_key] = ftype_val
        elif key == "Mode":
            # Mode: (1777)        Uid: ( user1)  Gid: (gfarmadm)
            value = value.replace("(", "").replace(")", "")
            # Mode: 1777        Uid:  user1  Gid: gfarmadm
            value, ug = value.split(None, 1)
            # Uid: user1  Gid: gfarmadm
            uid_key, ug_val = keyval(ug)
            # user1  Gid: gfarmadm
            uid_val, g = ug_val.split(None, 1)
            file_info[uid_key] = uid_val
            gid_key, gid_val = keyval(g)
            file_info[gid_key] = gid_val
        elif key == "Inode":
            # Inode: 3            Gen: 0
            value, gen = value.split(" ", 1)
            value = int(value)
            # Gen: 0
            gen_key, gen_val = keyval(gen)
            file_info[gen_key] = int(gen_val)
        elif key == "Links":
            # Links: 2            Ncopy: 1
            value, ncopy = value.split(" ", 1)
            value = int(value)
            # Ncopy: 1
            ncopy_key, ncopy_val = keyval(ncopy)
            file_info[ncopy_key] = int(ncopy_val)
        elif key in ("Access", "Modify", "Change"):
            # 2025-02-10 18:27:33.191688265 +0000
            t = value.split()
            if len(t) == 3:
                day = t[0]
                sec, nsec = t[1].split(".")
                usec = nsec[:6]  # 191688265 -> 191688
                zone = t[2]
                value = f"{day} {sec}.{usec} {zone}"
                value_sec = timestamp_to_unix(value)
                file_info[key + "Seconds"] = int(value_sec)
                file_info[key + "Nanos"] = int(nsec)
        elif key is None:
            continue
        file_info[key] = value
    # return Stat.parse_obj(file_info)  # Pydantic V1
    return Stat.model_validate(file_info)  # Pydantic V2


def from_rwx(rwx: Any, highchar: Any) -> Any:
    perm = 0
    highbit = 0
    r = rwx[0]
    w = rwx[1]
    x = rwx[2]
    if r == 'r':
        perm |= 0o4
    if w == 'w':
        perm |= 0o2
    if x == 'x':
        perm |= 0o1
    elif x == highchar:
        perm |= 0o1
        highbit = 0o1
    elif x == highchar.upper():
        highbit = 0o1
    return perm, highbit


class ACInfo(BaseModel):
    acl_type: str
    acl_name: str | None
    acl_perms: dict[str, bool]
    is_default: bool

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "acl_type": "user",
                    "acl_name": "name",
                    "acl_perms": {
                        "r": True,
                        "w": True,
                        "x": True,
                    },
                    "is_default": False,
                }
            ]
        }
    }


class ACList(BaseModel):
    acl: list[ACInfo]

    def make_acl_str(self, join_char: Any) -> str:
        acl_parts = []
        for acinfo in self.acl:
            prefix = "default:" if acinfo.is_default else ""
            type_part = f"{acinfo.acl_type}:"
            name_part = f"{acinfo.acl_name}:" if acinfo.acl_name else ":"
            r_part = "r" if acinfo.acl_perms["r"] else "-"
            w_part = "w" if acinfo.acl_perms["w"] else "-"
            x_part = "x" if acinfo.acl_perms["x"] else "-"
            acl_parts.append(f"{prefix}{type_part}{name_part}" +
                             f"{r_part}{w_part}{x_part}")
        return str(join_char.join(acl_parts))

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "acl": [
                        {
                            "acl_type": "user",
                            "acl_name": "name",
                            "acl_perms": "rwx",
                            "is_default": False,
                        }
                    ]
                }
            ]
        }
    }


def parse_gfgetfacl(acl_str: Any) -> ACList | None:
    acl = []
    lines = acl_str.strip().split('\n')
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if line.startswith('#'):
            continue

        is_default = False
        if line.startswith('default:'):
            is_default = True
            line = line[len('default:'):]

        match = re.match(r"(user|group|other)(?::([^:]*))?:([rwx-]+)", line)

        if match:
            acl_type = match.group(1)
            acl_name = match.group(2) if match.group(2) else None
            acl_perms = {}
            for key in ["r", "w", "x"]:
                acl_perms[key] = key in match.group(3)
            acl.append(ACInfo(acl_type=acl_type,
                              acl_name=acl_name,
                              acl_perms=acl_perms,
                              is_default=is_default))

    return ACList(acl=acl)


def parse_gfcksum(data: Any) -> Any:
    checksums = []
    for line in data.strip().splitlines():
        parts = line.strip().split(maxsplit=3)
        if len(parts) == 4 and "no checksum" not in line:
            cksum, cksum_type, size, path = parts
            parse_cksum_type = re.sub(r"^\((.*)\)$", r"\1", cksum_type)
            checksums.append({"cksum": cksum,
                              "cksum_type": parse_cksum_type,
                              "size": size,
                              "path": path})
    return checksums


#############################################################################
async def gfwhoami(env: Any) -> Any:
    args: list[str] = []
    return await asyncio.create_subprocess_exec(
        'gfwhoami', *args,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE)


async def gfrm(env: Any, path: Any, force: Any=False, recursive: Any=False) -> Any:
    args = []
    if force:
        args.append("-f")
    if recursive:
        args.append("-r")
    args.append(path)
    return await asyncio.create_subprocess_exec(
        'gfrm', *args,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE)


async def gfmv(env: Any, src: Any, dest: Any) -> Any:
    args = [src, dest]
    return await asyncio.create_subprocess_exec(
        'gfmv', *args,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE)


def sync_gfexport(env: Any, path: Any) -> Any:
    args = ['gfexport', path]
    return subprocess.Popen(
        args, shell=False, close_fds=True,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL), args


async def gfexport(env: Any, path: Any) -> Any:
    args = [path]
    return await asyncio.create_subprocess_exec(
        'gfexport', *args,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE), args


async def gfreg(env: Any, path: Any, mtime: Any) -> Any:
    if mtime:
        args = ['-M', str(mtime)]
    else:
        args = []
    args += ['-', path]
    return await asyncio.create_subprocess_exec(
        'gfreg', *args,
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE), args


async def gfls(env: Any,
               path: Any,
               _all: Any=False,
               _recursive: Any=False,
               _long: Any=False,
               _T: Any=False,
               effperm: Any=False) -> Any:
    args = []
    if _all:
        args.append('-a')
    if _recursive:
        args.append('-R')
    if _long:
        args.append('-l')
    if _T:
        args.append('-T')
    if effperm:
        args.append('-e')
    args.append(path)
    return await asyncio.create_subprocess_exec(
        'gfls', *args,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT)


class Gfls_Entry:
    name: str | None = None
    path: str | None = None
    mode_str: str | None = None
    is_file: bool | None = None
    is_dir: bool | None = None
    is_sym: bool | None = None
    linkname: str | None = None
    nlink: int | None = None
    uname: str | None = None
    gname: str | None = None
    size: int | None = None
    mtime: float | None = None
    perms: str | None = None

    def __init__(
            self,
            name: str | None = None,
            nlink: int | None = None,
            uname: str | None = None,
            gname: str | None = None,
            size: int | None = None,
            dirname: str | None = None,
            mtime_str: str | None = None,
            mode_str: str | None = None,
            perms: str | None = None) -> None:
        self.name = name
        self.nlink = nlink
        self.uname = uname
        self.gname = gname
        self.size = size
        self.perms = perms
        self.set_dirname(dirname)
        self.set_mtime(mtime_str)
        self.set_mode(mode_str)
        self.set_linkname(name, self.is_sym)

    def set_dirname(self, dirname: Any) -> None:
        self.dirname = dirname
        if dirname is not None:
            if self.name == "." or self.name is None:
                self.path = dirname
            else:
                self.path = os.path.join(self.dirname, self.name)

    def set_mode(self, mode_str: Any) -> None:
        self.mode_str = mode_str
        if mode_str is None:
            self.mode = None
            self.is_dir = None
            self.is_sym = None
            return
        mode = 0
        perm, highbit = from_rwx(mode_str[1:4], 's')
        mode |= (perm << 6)
        mode |= (highbit << 11)
        perm, highbit = from_rwx(mode_str[4:7], 's')
        mode |= (perm << 3)
        mode |= (highbit << 10)
        perm, highbit = from_rwx(mode_str[7:10], 't')
        mode |= perm
        mode |= (highbit << 9)
        self.mode = mode
        self.is_dir = mode_str.startswith('d')
        self.is_sym = mode_str.startswith('l')

    def set_mtime(self, mtime_str: Any) -> None:
        self.mtime_str = mtime_str
        if mtime_str is None:
            self.mtime = None
            return
        for fmt in ("%b %d %H:%M:%S %Y", "%b %d %Y"):
            try:
                self.mtime = time.mktime(time.strptime(mtime_str, fmt))
                return
            except ValueError:
                continue
        now = datetime.now()
        # gfls omits the year only for times within about half a year of now,
        # in the past or the future, so the nearest candidate is the real one.
        candidates: list[datetime] = []
        for year in (now.year - 1, now.year, now.year + 1):
            # Feb 29 exists only in leap years.
            with contextlib.suppress(ValueError):
                candidates.append(
                    datetime.strptime(f"{year} {mtime_str}", "%Y %b %d %H:%M")
                )
        self.mtime = min(candidates, key=lambda c: abs(c - now)).timestamp()

    def set_linkname(self, name: Any, is_sym: Any) -> None:
        self.linkname = ''
        if is_sym is None:
            return
        if is_sym:
            pair = name.split(' -> ', 1)
            self.name = pair[0]
            self.linkname = pair[1] if len(pair) > 1 else ''

    def set_line(self, line: Any) -> None:
        self.line = line

    def json_dump(self) -> Any:
        return {
            "mode_str": self.mode_str,
            "is_file": not self.is_dir and not self.is_sym,
            "is_dir": self.is_dir,
            "is_sym": self.is_sym,
            "linkname": self.linkname,
            "nlink": self.nlink,
            "uname": self.uname,
            "gname": self.gname,
            "size": self.size,
            "mtime": self.mtime,
            "name": self.name,
            "path": self.path,
            "perms": self.perms
        }

    def line_dump(self) -> Any:
        return self.line

    def parse(
        line: Any,
        is_file: Any,
        long_format: Any,
        full_format_time: Any,
        effperm: Any,
        dirname: Any = None,
    ) -> Any:
        if not long_format:
            return line

        split_count = 8
        if effperm:
            split_count += 1
        if full_format_time:
            split_count += 1

        m = re.match(rf"^\s*((?:\S+\s+){{{split_count - 1}}}\S+)\s(.*)$", line)
        if not m:
            return line
        parts = m.group(1).split()
        parts.append(m.group(2))

        perms = parts.pop(0) if effperm else None
        mode_str = parts.pop(0)
        nlink = int(parts.pop(0))
        uname = parts.pop(0)
        gname = parts.pop(0)
        size = int(parts.pop(0))
        month = parts.pop(0)
        day = parts.pop(0)
        time = parts.pop(0)
        if full_format_time:
            year = parts.pop(0)
            mtime_str = f"{month} {day} {time} {year}"
        else:
            mtime_str = f"{month} {day} {time}"

        name = parts.pop(0)
        new_entry = Gfls_Entry(name, nlink, uname, gname,
                               size, dirname, mtime_str, mode_str, perms)

        if is_file and new_entry.name is not None:
            new_entry.name = os.path.basename(new_entry.name)

        new_entry.set_line(line)

        return new_entry


async def gfls_generator(
        env: Any,
        path: Any,
        is_file: Any,
        show_hidden: bool = True,
        recursive: bool = False,
        long_format: bool = True,
        time_format: Literal['full', 'short'] = 'full',
        effperm: bool = False,
        ign_err: bool = False) -> AsyncGenerator[str | Gfls_Entry, None]:
    dirname = os.path.dirname(path) if is_file else path
    p = await gfls(
        env, path, show_hidden, recursive, long_format, time_format == "full", effperm
    )

    elist: list[str] = []
    stderr_task = asyncio.create_task(log_stderr("gfls", p, elist))
    seen_lines: deque[str] = deque(maxlen=20)
    pending_entry: Gfls_Entry | None = None

    async for raw in p.stdout:  # Get each line separated by a newline (\n)
        line = raw.decode("utf-8", errors="replace").rstrip("\n")
        if not line:
            continue
        # Bound diagnostic memory to the last 20 lines and 256 UTF-8 bytes per line.
        seen_lines.append(line.encode("utf-8")[:256].decode("utf-8", errors="ignore"))

        entry = None
        try:
            entry = Gfls_Entry.parse(
                line=line,
                is_file=is_file,
                long_format=long_format,
                full_format_time=(time_format == 'full'),
                effperm=effperm,
            )
        except Exception as e:
            logger.error(f"gfls_generator: {str(e)}")
            logger.debug(line)
        if isinstance(entry, Gfls_Entry):
            if pending_entry is not None:
                yield pending_entry
            entry.set_dirname(dirname)
            pending_entry = entry
            continue

        if (
            long_format
            and pending_entry is not None
            and not (recursive and line.endswith(":"))
        ):
            # Continuation line of a filename containing a newline (\n)
            pending_entry.name = f"{pending_entry.name}\n{line}"
            pending_entry.set_dirname(dirname)
            continue

        if pending_entry is not None:
            yield pending_entry
            pending_entry = None

        if recursive:
            dirname = os.path.normpath(line[:-1])
        else:
            yield line

    if pending_entry is not None:
        yield pending_entry

    await stderr_task
    return_code = await p.wait()

    if not ign_err and return_code != 0:
        msg = "\n".join(elist) if len(elist) > 0 else "\n".join(seen_lines)
        raise RuntimeError(msg)


async def gfmkdir(env: Any, path: Any, p: Any=False) -> Any:
    args = []
    if p:
        args.append('-p')
    args.append(path)
    return await asyncio.create_subprocess_exec(
        'gfmkdir', *args,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE)


async def gfrmdir(env: Any, path: Any) -> Any:
    args = [path]
    return await asyncio.create_subprocess_exec(
        'gfrmdir', *args,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE)


async def gfln(env: Any, srcpath: Any, linkpath: Any, symlink: Any) -> Any:
    args = []
    if symlink:
        args.append("-s")
    args.append(srcpath)
    args.append(linkpath)

    return await asyncio.create_subprocess_exec(
        'gfln', *args,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE)


async def gfstat(env: Any, path: Any, metadata: Any, check_symlink: Any=None) -> Any:
    args = []
    if metadata:
        args.append('-M')
    if check_symlink:
        args.append('-l')
    args.append(path)
    return await asyncio.create_subprocess_exec(
        'gfstat', *args,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE)


async def gfchmod(env: Any, path: Any, mode: Any) -> Any:
    args = [mode, path]
    return await asyncio.create_subprocess_exec(
        'gfchmod', *args,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE)


async def gfcksum(
    env: Any,
    cmd: str | None = None,
    paths: list[str] | None = None,
    host: str | None = None,
) -> Any:
    args = []
    if cmd:
        args.append(f"-{cmd}")
    if paths:
        args.extend(paths)
    if host:
        args.extend(["-h", host])

    return await asyncio.create_subprocess_exec(
        'gfcksum', *args,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE), args


async def gfptar(env: Any,
                 cmd: str,
                 outdir: Any,
                 basedir: Any,
                 src: list[str],
                 options: Any=None,
                 workdir: str=DEFAULT_TARTMP) -> Any:
    args = []
    if options:
        args.extend(options)
    args.append(f"--workdir={workdir}")

    if cmd == "x":
        args.extend([f"-{cmd}", outdir, basedir])
        if len(src) > 0:
            args.extend(src)
    elif cmd == "t":
        args.extend([f"-{cmd}", basedir])
    else:
        args.extend([f"-{cmd}", outdir, "-C", basedir, "--"])
        args.extend(src)

    return await asyncio.create_subprocess_exec(
        'gfptar', *args,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE), args


async def gfuser(env: Any, username: str | None = None, cmd: str | None = None) -> Any:
    args = []
    if cmd:
        args.append(f"-{cmd}")
    if username:
        args.append(username)
    return await asyncio.create_subprocess_exec(
        'gfuser', *args,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE), args


async def gfgroup(
    env: Any, groupname: str | None = None, cmd: str | None = None
) -> Any:
    args = []
    if cmd is not None:
        args.append(f"-{cmd}")
    if groupname is not None:
        args.append(groupname)
    return await asyncio.create_subprocess_exec(
        'gfgroup', *args,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE), args


async def gfsetfacl(env: Any, path: Any,
                    _b: Any=False, _k: Any=False, _n: Any=False, _r: Any=False,
                    acl_spec: Any=None, acl_file: Any=None) -> Any:
    args = []
    if _b:
        args.append("-b")
    if _k:
        args.append("-k")
    if _n:
        args.append("-n")
    if _r:
        args.append("-r")
    if acl_spec is not None:
        args.extend(["-m", acl_spec])
    elif acl_file is not None:
        args.extend(["-M", acl_file])
    args.append(path)
    return await asyncio.create_subprocess_exec(
        'gfsetfacl', *args,
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE), args


async def gfgetfacl(env: Any, path: Any) -> Any:
    args = [path]
    return await asyncio.create_subprocess_exec(
        'gfgetfacl', *args,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE), args


async def get_username(env: Any, raise_on_error: bool = False) -> Any:
    p = await gfwhoami(env)
    elist: list[str] = []
    stderr_task = asyncio.create_task(log_stderr("gfwhoami", p, elist))
    data = await p.stdout.read()
    stdout = data.decode()
    await stderr_task
    return_code = await p.wait()
    if return_code != 0:
        user = get_user_from_env(env)
        ipaddr = get_client_ip_from_env(env)
        err = ','.join(elist)
        logger.error(f"{ipaddr}:0 user={user}, cmd=gfwhoami, {err}")
        if raise_on_error:
            raise classify_gfarm_error(elist)
        return None
    return stdout.rstrip()


async def get_groupuser(env: Any, groupname: Any) -> Any:
    p, _ = await gfgroup(env, groupname)
    elist: list[str] = []
    stderr_task = asyncio.create_task(log_stderr("gfgroup", p, elist))
    data = await p.stdout.read()
    stdout = data.decode()
    await stderr_task
    return_code = await p.wait()
    if return_code != 0:
        return None
    parts = stdout.strip().split(None)
    if len(parts) < 2:
        return []
    return parts[1:]


class FileInfo:
    exists: bool
    is_file: bool
    size: int
    mtime: int | None = None

    def __init__(self, exists: bool, is_file: bool, size: int,
                 mtime: int | None = None) -> None:
        self.exists = exists
        self.is_file = is_file
        self.size = size
        self.mtime = mtime


async def get_file_info(env: Any, path: Any) -> FileInfo:
    metadata = False
    proc = await gfstat(env, path, metadata)
    elist: list[str] = []
    stderr_task = asyncio.create_task(log_stderr("gfstat", proc, elist))
    data = await proc.stdout.read()
    stdout = data.decode()
    await stderr_task
    return_code = await proc.wait()
    if return_code != 0:
        err = classify_gfarm_error(elist)
        # err.stderr = elist
        raise err
    st = parse_gfstat(stdout)
    exists = True
    is_file = (st.Filetype == "regular file")
    size = st.Size
    mtime = int(st.ModifySeconds) if st.ModifySeconds else None
    logger.debug(f"get_file_info: {exists}, {is_file}, {size}")
    return FileInfo(
        exists=exists,
        is_file=is_file,
        size=size,
        mtime=mtime,
    )


async def can_access(env: Any, path: Any, check_perm: Any="w") -> Any:
    try:
        info = await get_file_info(env, path)
    except Exception:
        return False
    async for entry in gfls_generator(
        env, path, info.is_file, recursive=False, effperm=True
    ):
        if (isinstance(entry, Gfls_Entry) and entry.perms is not None
                and check_perm in entry.perms):
            return True
    return False


async def match_checksum(
    env: Any, method: Any, apiname: Any, src: Any, dst: Any, elist: Any
) -> Any:
    # check sum
    paths = [src, dst]
    opname = "gfcksum"
    log_operation(env, method, apiname, opname, src)
    proc_cksum, _ = await gfcksum(env, paths=paths)
    stdout = await read_proc_output(opname, proc_cksum, elist)
    if stdout is None:
        return None, "gfcksum failed"
    cksums = parse_gfcksum(stdout)
    if len(cksums) != 2:
        return None, "no checksum"
    src, dst = cksums
    if src["cksum"] != dst["cksum"]:
        return False, (
            f"checksum mismatch: "
            f'{src["path"]}:{src["cksum"]}({src["cksum_type"]})'
            ' '
            f'{dst["path"]}:{dst["cksum"]}({dst["cksum_type"]})'
        )
    return True, None


async def gfuser_info(env: Any, gfarm_username: Any) -> Any:
    proc, _ = await gfuser(env, gfarm_username, "l")
    elist: list[str] = []
    stderr_task = asyncio.create_task(log_stderr("gfuser", proc, elist))
    res = await proc.stdout.read()
    stdout = res.decode()
    await stderr_task
    return_code = await proc.wait()
    if return_code != 0:
        raise RuntimeError(stdout)

    gfarm_info = stdout.split(":", 3)
    if (len(gfarm_info) < 4):
        raise RuntimeError(gfarm_info)
    name = gfarm_info[0]
    authority = gfarm_info[1]
    home_directory = gfarm_info[2]
    identifier = gfarm_info[3]
    return name, authority, home_directory, identifier


async def get_lsinfo(
    env: Any,
    path: Any,
    depth: Any,
    recursive_max_depth: int = DEFAULT_RECURSIVE_MAX_DEPTH,
) -> Gfls_Entry:
    if depth > recursive_max_depth:
        raise RuntimeError(
            f"Reached maximum symlink follow limit ({depth})")
    try:
        info = await get_file_info(env, path)
    except Exception:
        info = FileInfo(exists=False, is_file=False, size=0, mtime=0)

    async for entry in gfls_generator(
        env, path, info.is_file, show_hidden=True, recursive=False
    ):
        if not isinstance(entry, Gfls_Entry):
            continue
        entry.name = os.path.basename(path)
        if entry.is_sym and entry.linkname is not None:
            if ":" in entry.linkname or \
                    entry.linkname.startswith("/"):
                nextpath = entry.linkname
            else:
                nextpath = posixpath.normpath(
                    posixpath.join(os.path.dirname(path),
                                   entry.linkname))
            if info.exists:
                return await get_lsinfo(
                    env, nextpath, depth + 1, recursive_max_depth
                )
            else:
                raise FileNotFoundError(nextpath)
        return entry
    raise FileNotFoundError(path)


#############################################################################
async def log_stderr(command: str,
                     process: asyncio.subprocess.Process,
                     elist: list[str]) -> None:
    if process.stderr is None:
        return
    while True:
        line = await process.stderr.readline()
        if line:
            msg = line.decode().strip()
            logger.debug(f"STDERR: {command}: {msg}")
            elist.append(msg)
        else:
            break


def last_emsg(elist: Any) -> Any:
    if len(elist) > 0:
        return elist[-1]
    return ""


def is_utf8(s: Any) -> Any:
    try:
        s.encode('utf-8').decode('utf-8')
        return True
    except Exception:
        return False


class AuthenticationError(Exception):
    # Unauthenticated: missing/invalid/expired credentials.
    def __init__(self, message: Any, *, stderr: Any=None) -> None:
        super().__init__(message)
        self.stderr = stderr or []


def classify_gfarm_error(elist: list[str]) -> Any:
    errstr = str(elist).lower()
    msg = last_emsg(elist)
    if "no such file or directory" in errstr:
        return FileNotFoundError(msg)
    if "unknown host" in errstr:
        return FileNotFoundError(msg)
    if "permission denied" in errstr:
        return PermissionError(msg)
    if "connection refused" in errstr:
        return ConnectionRefusedError(msg)
    if "authentication error" in errstr:
        return AuthenticationError(msg)
    return RuntimeError(msg or "Internal Server Error")


async def read_proc_output(opname: Any, proc: Any, elist: Any) -> Any:
    stderr_task = asyncio.create_task(log_stderr(opname, proc, elist))
    data = await proc.stdout.read()
    stdout = data.decode()
    await stderr_task
    return_code = await proc.wait()
    if return_code != 0:
        return None
    return stdout
