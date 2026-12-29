"""Getting the samples' files, and cutting them down to fewer reads."""
import gzip
import hashlib
import http.client
import itertools
import os
import random
import time
import urllib.request
import zlib

from .benchmark import Problem


def is_url(place):
    return place.startswith(("https://", "http://", "ftp://"))


def file_of(benchmark, sample, column):
    """Where a sample's file is, or will be once downloaded."""
    place = benchmark.samples[sample][column]
    if is_url(place):
        first = benchmark.samples[sample].get("first_pairs")
        return benchmark.path("data", sample, (f"first-{first}-" if first else "") + os.path.basename(place))
    return os.path.normpath(benchmark.path(os.path.expanduser(place)))


def missing(benchmark, sample):
    return [c for c in benchmark.files if not os.path.exists(file_of(benchmark, sample, c))]


def download(url, path, md5=None):
    """Download `url` whole or not at all, going on from where the server broke off."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    part, failures = path + ".part", 0
    open(part, "wb").close()
    while True:
        have = os.path.getsize(part)
        try:
            request = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
            with urllib.request.urlopen(request, timeout=60) as r:
                again = have and r.status != 206
                size = (0 if again else have) + int(r.headers["Content-Length"])
                with open(part, "wb" if again else "ab") as f:
                    while chunk := r.read1(1 << 20):
                        f.write(chunk)
            if os.path.getsize(part) == size:
                break
            error = "the connection was closed"
        except (OSError, http.client.HTTPException) as e:
            error = e
        failures = 0 if os.path.getsize(part) > have else failures + 1
        if failures == 6 or getattr(error, "code", None) == 404:
            os.remove(part)
            raise Problem(f"Could not download {url}: {error}")
        time.sleep(2 + 10 * failures)
    if md5 and digest(part) != md5:
        os.remove(part)
        raise Problem(f"{url} doesn't have the checksum in the list of samples. It may have changed.")
    os.replace(part, path)


def download_first(url, path, pairs, md5=None):
    """Download only the first `pairs` reads of a gzipped FASTQ file, or all if it has fewer.
    `md5` is of the reads themselves, as compressing them again may give other files."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    part = path + ".part"
    for failures in range(1, 7):
        found = hashlib.md5()
        try:
            with urllib.request.urlopen(url, timeout=60) as r, gzip.open(r) as f, gzip.open(part, "wb", 4) as g:
                for line in itertools.islice(f, 4 * pairs):
                    found.update(line)
                    g.write(line)
            break
        except (OSError, EOFError, zlib.error, http.client.HTTPException) as e:
            os.path.exists(part) and os.remove(part)
            if failures == 6 or getattr(e, "code", None) == 404 or isinstance(e, gzip.BadGzipFile):
                raise Problem(f"Could not download the first reads of {url}: {e}")
            time.sleep(2 + 10 * (failures - 1))
    if md5 and found.hexdigest() != md5:
        os.remove(part)
        raise Problem(f"The first reads of {url} don't have the checksum in the list of samples. They may have changed.")
    os.replace(part, path)


def digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "md5").hexdigest()


def fetch(benchmark, sample):
    """Get the files of a sample that aren't there yet. Returns how many."""
    got = 0
    for column in missing(benchmark, sample):
        row = benchmark.samples[sample]
        if not is_url(row[column]):
            raise Problem(f"There is no {file_of(benchmark, sample, column)} ({column} of {sample})")
        path, md5 = file_of(benchmark, sample, column), row.get(column + "_md5")
        if row.get("first_pairs"):
            download_first(row[column], path, int(row["first_pairs"]), md5)
        else:
            download(row[column], path, md5)
        got += 1
    return got


def opened(path):
    return gzip.open(path, "rb") if path.endswith(".gz") else open(path, "rb")


def count_reads(path):
    with opened(path) as f:
        lines = sum(block.count(b"\n") for block in iter(lambda: f.read(1 << 20), b""))
    return lines // 4


def dilute(files, pairs, out, seed, sample):
    """Write about `pairs` read pairs of FASTQ `files` to the folder `out`.

    Each pair gets a random number once, whatever the level, so that the reads of
    a lower level are all in the higher ones, as in a serial dilution. Returns the
    new files and their number of pairs, or None if the sample has too few reads.
    """
    total = count_reads(files[0])
    if total < pairs:
        return None
    os.makedirs(out, exist_ok=True)
    new, kept = [], None
    for path in files:
        numbers, share, n = random.Random(f"{seed} {sample}"), pairs / total, 0
        target = os.path.join(out, os.path.basename(path).removesuffix(".gz") + ".gz")
        with opened(path) as f, gzip.open(target, "wb", 1) as g:
            while head := f.readline():
                read = head + f.readline() + f.readline() + f.readline()
                if numbers.random() < share:
                    g.write(read)
                    n += 1
        if kept not in (None, n):
            raise Problem(f"The files of {sample} don't have the same number of reads")
        kept = n
        new.append(target)
    return new, kept
