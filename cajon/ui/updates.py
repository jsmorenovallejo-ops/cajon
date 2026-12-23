"""La ventana de «Nueva actualización»: avisar, descargar con su barra y reiniciar en la versión nueva."""
from __future__ import annotations

import webbrowser

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from .. import APP_NAME, VERSION
from .. import updater as UP
from . import util
from .widgets import AquaProgress, Sheet

LATER, NOW, CANCEL, READY, FAILED = "Más tarde", "Actualizar ahora", "Cancelar", "listo", "fallo"


class _DownloadSheet(Sheet):
    """Hoja con la barra: solo se cierra con Cancelar o cuando acaba la descarga (Intro no hace nada)."""

    def __init__(self, host: QWidget, top: int, version: str):
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 4, 0, 0)
        self.bar = AquaProgress()
        self.label = QLabel("Conectando…")
        self.label.setObjectName("Muted")
        v.addWidget(self.bar)
        v.addWidget(self.label)
        super().__init__(host, top, f"Descargando {APP_NAME} {version}…", "", [CANCEL], "", CANCEL, "app", box)

    def _finish(self, label: str) -> None:
        if label:
            super()._finish(label)


class Updates(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.w = win
        self._busy = False

    def start(self) -> None:
        """Al abrir Cajón. Sin internet, o si estás al día, no se nota nada."""
        if self.w.settings.check_updates and UP.exe_path() is not None:
            self._check(manual=False)

    def check_now(self) -> None:
        self._check(manual=True)

    def _check(self, manual: bool) -> None:
        if self._busy:
            return
        self._busy = True
        if manual:
            self.w.lcd_flash("Actualizaciones", "Buscando…", 4000)

        def done(u):
            self._busy = False
            if u is not None:
                self.offer(u)
            elif manual:
                self.w.sheet(f"{APP_NAME} está al día", f"Tienes la última versión, la {VERSION}.", ["Vale"], "Vale")

        def fail(_err):
            self._busy = False
            if manual:
                self.w.sheet("No se ha podido buscar", "Comprueba que tienes internet y vuelve a probar en un rato.",
                             ["Vale"], "Vale")
        self.w.runner.run(lambda _p, _c: UP.check(), done, fail)

    def offer(self, u: UP.Update) -> None:
        if any(s.isVisible() for s in self.w.findChildren(Sheet)):  # no tapar otro aviso
            QTimer.singleShot(2000, lambda: self.offer(u))
            return
        news = "\n".join(f"•  {x}" for x in u.notes)
        text = (f"Tienes la {VERSION}." + (f" Novedades:\n\n{news}" if news else "")
                + f"\n\nSe descargan {util.size(u.size)} y Cajón se vuelve a abrir solo con la versión nueva. Tu música, "
                  "tus cajones, tus sets y tus ajustes se quedan como están.")
        if self.w.sheet(f"Nueva actualización: {APP_NAME} {u.version}", text, [LATER, NOW], NOW, LATER) == NOW:
            self.install(u)

    def install(self, u: UP.Update) -> None:
        exe = UP.exe_path()
        if exe is None:  # ejecutado desde el código: no hay .exe que cambiar
            webbrowser.open(UP.PAGE)
            return
        sh = _DownloadSheet(self.w, self.w.toolbar.height(), u.version)
        got: dict[str, object] = {}

        def job(progress, cancel):
            try:
                return UP.download(u, exe, progress, cancel)
            except (UP.CannotWrite, InterruptedError) as e:
                return e

        def prog(_phase, n, total):
            sh.bar.set_fraction(n / total if total else None)
            sh.label.setText(f"{util.size(n)} de {util.size(total)}")

        def done(res):
            got["res"] = res
            sh._finish(FAILED if isinstance(res, Exception) else READY)

        def fail(err):
            kind, _, msg = err.strip().splitlines()[-1].partition(": ")
            got["res"] = msg if kind == "ValueError" else "comprueba tu conexión a internet"
            sh._finish(FAILED)
        task = self.w.runner.run(job, done, fail, prog)
        ans = sh.exec()
        if ans == READY:
            self._restart(str(got["res"]))
        elif ans == CANCEL:
            task.cancel.set()
        elif isinstance(got["res"], UP.CannotWrite):
            self._by_hand("Windows no deja cambiar el programa en la carpeta donde está.")
        else:
            self._by_hand(f"No se ha podido descargar: {got['res']}.")

    def _by_hand(self, why: str) -> None:
        go = "Abrir la página"
        if self.w.sheet("No se ha podido actualizar solo", why + " Cajón sigue como estaba. Puedes descargar la versión "
                        "nueva a mano y ponerla en el sitio de la que tienes.", ["Ahora no", go], go, "Ahora no") == go:
            webbrowser.open(UP.PAGE)

    def _restart(self, new: str) -> None:
        """Nunca a medias de mover o copiar archivos: espera a que acabe lo que esté en marcha."""
        if self.w.heavy:
            self.w.lcd_flash("Actualización lista", "Se instala en cuanto acabe esta tarea", 4000)
            QTimer.singleShot(1000, lambda: self._restart(new))
            return
        self.w.stop_quality()
        self.w.update_path = new   # app.main cambia el .exe y lo abre cuando la ventana ya se ha cerrado
        self.w.close()
