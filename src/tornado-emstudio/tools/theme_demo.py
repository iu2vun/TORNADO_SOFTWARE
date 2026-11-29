"""Finestra di prova del tema HP 9845C: con --shot FILE salva uno screenshot offscreen."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QPlainTextEdit,
                               QProgressBar, QPushButton, QSlider, QTableWidget, QTableWidgetItem, QTabWidget, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget, QSplitter)
from PySide6.QtCore import Qt
from tornado_ui import CrtOverlay, SoftKeyBar, apply_theme


class Win(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("EMSTUDIO - demo tema HP 9845C")
        mb = self.menuBar()
        for m in ("File", "Modifica", "Vista", "Geometria", "Simulazione", "Risultati", "Aiuto"):
            mb.addMenu(m)
        c = QWidget(); self.setCentralWidget(c)
        v = QVBoxLayout(c); v.setContentsMargins(4, 4, 4, 0)
        top = QSplitter(Qt.Orientation.Horizontal)
        tree = QTreeWidget(); tree.setHeaderLabels(["PROGETTO"])
        root = QTreeWidgetItem(["FILTRO_PB"]); tree.addTopLevelItem(root)
        for n in ("SUBSTRATO", "GEOMETRIA", "MATERIALI", "MESH", "PORTE", "ECCITAZIONE"):
            it = QTreeWidgetItem([n]); root.addChild(it)
        root.child(1).addChild(QTreeWidgetItem(["Line_in"])); root.child(1).addChild(QTreeWidgetItem(["Stub_1"]))
        tree.expandAll(); tree.setCurrentItem(root.child(1).child(1))
        top.addWidget(tree)
        tabs = QTabWidget()
        pg = QWidget(); f = QVBoxLayout(pg)
        r = QHBoxLayout(); r.addWidget(QLabel("Larghezza (mm)")); e = QLineEdit("1.20"); r.addWidget(e)
        r.addWidget(QLabel("Layer")); cb = QComboBox(); cb.addItems(["Top copper", "Bottom copper"]); r.addWidget(cb)
        f.addLayout(r)
        f.addWidget(QCheckBox("Conduttore perfetto (PEC)"))
        sl = QSlider(Qt.Orientation.Horizontal); sl.setValue(40); f.addWidget(sl)
        pb = QProgressBar(); pb.setValue(38); f.addWidget(pb)
        bt = QHBoxLayout(); b1 = QPushButton("Applica"); b1.setProperty("primary", True); bt.addWidget(b1); bt.addWidget(QPushButton("Annulla")); bt.addStretch(); f.addLayout(bt)
        f.addStretch()
        tabs.addTab(pg, "PROPRIETA"); tabs.addTab(QWidget(), "MESH")
        top.addWidget(tabs)
        tb = QTableWidget(4, 3); tb.setHorizontalHeaderLabels(["f / GHz", "S21 / dB", "S11 / dB"])
        for i, row in enumerate([("0.100", "-0.25", "-41.2"), ("0.750", "-0.26", "-28.0"), ("1.500", "-3.05", "-9.9"), ("2.250", "-17.8", "-0.1")]):
            for j, t in enumerate(row):
                tb.setItem(i, j, QTableWidgetItem(t))
        tb.selectRow(2)
        top.addWidget(tb)
        top.setSizes([200, 420, 360])
        v.addWidget(top, 3)
        log = QPlainTextEdit(); log.setReadOnly(True)
        log.setPlainText("> RUN FILTRO_PB\n  mesh 412 x 96 x 38 celle\n  timestep 11200 / 30000   energia -34.2 dB")
        v.addWidget(log, 1)
        self.sk = SoftKeyBar(self)
        self.sk.set_keys([("GEOM", None), ("MESH", None), ("PORTE", None), ("MATERIALI", None), ("RUN", None), ("STOP", None), ("RESULT", None), ("FILE", None)])
        v.addWidget(self.sk)
        self.statusBar().showMessage("PRONTO. PROGETTO SALVATO.")


def main():
    shot = sys.argv[sys.argv.index("--shot") + 1] if "--shot" in sys.argv else None
    app = QApplication.instance() or QApplication(sys.argv)
    app.setOrganizationName("Tornado Laboratori"); app.setApplicationName("tema_demo")
    apply_theme(app)
    w = Win(); w.resize(1100, 640)
    crt = CrtOverlay(w)
    w.show()
    if shot:
        for _ in range(3):
            app.processEvents()
        crt._refresh(); app.processEvents()
        w.grab().save(shot)
        return 0
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
