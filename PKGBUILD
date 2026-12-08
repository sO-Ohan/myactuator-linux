# Local package: build with `makepkg -si` from this directory.
pkgname=rmdsetup
pkgver=0.1.0
pkgrel=1
pkgdesc="Native Linux setup tool for MyActuator RMD motors (CAN/SocketCAN, USBCAN-Z, RS485)"
arch=('any')
license=('LicenseRef-unknown')
depends=('python' 'python-pyusb' 'python-pyserial')
optdepends=('pyside6: GUI'
            'python-pyqtgraph: live plots'
            'python-openpyxl: XLSX import/export')
makedepends=('python-build' 'python-installer' 'python-setuptools' 'python-wheel')

build() {
  cd "$startdir"
  python -m build --wheel --no-isolation --outdir "$srcdir/dist"
}

package() {
  python -m installer --destdir="$pkgdir" "$srcdir"/dist/*.whl
  install -Dm644 "$startdir/packaging/99-usbcan-z.rules" "$pkgdir/usr/lib/udev/rules.d/99-usbcan-z.rules"
  install -Dm644 "$startdir/packaging/rmdsetup.desktop" "$pkgdir/usr/share/applications/rmdsetup.desktop"
}
