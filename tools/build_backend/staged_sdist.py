"""Keep setuptools' temporary sdist release tree out of the checkout root."""

from pathlib import Path
from tempfile import TemporaryDirectory

from setuptools.command.sdist import sdist


class StagedSdist(sdist):
    def make_distribution(self) -> None:
        name = self.distribution.get_fullname()
        staging = Path("_build") / "setuptools"
        staging.mkdir(parents=True, exist_ok=True)
        archive_base = str(Path(self.dist_dir) / name)
        self.archive_files = []
        with TemporaryDirectory(prefix="sdist-", dir=staging) as directory:
            with self._remove_os_link():
                self.make_release_tree(str(Path(directory) / name), self.filelist.files)
            for archive_format in sorted(self.formats, key=lambda fmt: fmt == "tar"):
                archive = self.make_archive(
                    archive_base,
                    archive_format,
                    root_dir=directory,
                    base_dir=name,
                    owner=self.owner,
                    group=self.group,
                )
                self.archive_files.append(archive)
