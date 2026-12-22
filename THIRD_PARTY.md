# Third-party software

Crate Rescue is released under the MIT licence, see [LICENSE](LICENSE). The downloadable apps also
contain these components, unchanged, under their own licences:

| Component | Licence |
| --- | --- |
| [Python](https://www.python.org) | PSF-2.0 |
| [Qt 6](https://www.qt.io) and [Qt for Python (PySide6, Shiboken6)](https://pyside.org) | LGPL-3.0 |
| [pyrekordbox](https://github.com/dylanljones/pyrekordbox) | MIT |
| [SQLAlchemy](https://www.sqlalchemy.org) | MIT |
| [sqlcipher3](https://github.com/laggykiller/sqlcipher3) with SQLCipher | zlib, BSD-3-Clause |
| [OpenSSL](https://www.openssl.org) | Apache-2.0 |
| [tinytag](https://github.com/tinytag/tinytag) | MIT |
| [construct](https://github.com/construct/construct) | MIT |
| [NumPy](https://numpy.org) | BSD-3-Clause |
| [psutil](https://github.com/giampaolo/psutil) | BSD-3-Clause |
| [bidict](https://github.com/jab/bidict) | MPL-2.0 |
| [python-dateutil](https://github.com/dateutil/dateutil) | BSD-3-Clause, Apache-2.0 |
| [packaging](https://github.com/pypa/packaging) | Apache-2.0, BSD-2-Clause |
| [PyInstaller](https://pyinstaller.org) bootloader | GPL-2.0 with an exception for bundled apps |

Qt is used under the LGPL. You can replace it by running the app from source with another version
of PySide6, or by building the app again with `python build.py`.
