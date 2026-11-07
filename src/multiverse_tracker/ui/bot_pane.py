from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QLineEdit,
                               QPushButton, QFileDialog, QPlainTextEdit, QLabel)
from multiverse_tracker.address import normalize, InvalidAddress
from multiverse_tracker.session import protocol as p
from multiverse_tracker.ui.models import RowsModel, table, refresh
from multiverse_tracker.ui.command_line import CommandLine


class BotPane(QWidget):
    def __init__(self, host):
        super().__init__(); self.host = host; self.running = False; self.pending_start = False
        layout = QVBoxLayout(self); form = QFormLayout()
        self.address = QLineEdit(); self.admin_slot = QLineEdit(); self.admin_slot.setPlaceholderText('First YAML slot by name')
        self.password = QLineEdit(); self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.players_dir = QLineEdit(); browse = QPushButton('Browse…')
        folder = QHBoxLayout(); folder.addWidget(self.players_dir); folder.addWidget(browse)
        browse.clicked.connect(self.browse)
        form.addRow('Room address', self.address); form.addRow('Admin slot', self.admin_slot)
        form.addRow('Admin password', self.password); form.addRow('Players YAML folder', folder)
        layout.addLayout(form); self.button = QPushButton('Start bot'); layout.addWidget(self.button)
        self.button.clicked.connect(self.toggle)
        self.status = QLabel('Stopped'); layout.addWidget(self.status)
        self.model = RowsModel([('name', 'Slot'), ('count', 'In logic'), ('state', 'State'),
            ('stuck_seconds', 'Stuck seconds'), ('hints_used', 'Hints used'), ('cap', 'Cap'),
            ('next_eligible_at', 'Next eligible'), ('presence', 'Presence'), ('paused', 'Paused'), ('opted_out', 'Opt out')])
        self.view = table(self.model); layout.addWidget(self.view)
        actions = QHBoxLayout()
        for label, action in [('Pause / Resume', self.pause), ('Opt out / In', self.opt_out),
                              ('Grant now', self.grant_now), ('Reset cooldown', self.reset_cooldown)]:
            button = QPushButton(label); button.clicked.connect(action); actions.addWidget(button)
        layout.addLayout(actions)
        self.admin_line = CommandLine(); self.admin_line.setPlaceholderText('Admin /command (shared with Console)')
        self.admin_line.set_names(p.Names([], [], [], ['/help', '/players', '/hint', '/hint_location', '/options',
                                                       '/option', '/save', '/kick', '/release', '/collect', '/alias']))
        self.admin_line.submitted.connect(lambda text: host.send(p.BotAdmin(text)))
        layout.addWidget(self.admin_line)
        self.log = QPlainTextEdit(); self.log.setReadOnly(True); self.log.setMaximumBlockCount(5000)
        layout.addWidget(self.log)

    def browse(self):
        path = QFileDialog.getExistingDirectory(self, 'Players YAML folder', self.players_dir.text())
        if path: self.players_dir.setText(path)

    def toggle(self):
        if self.running:
            self.host.send(p.BotStop()); self.pending_start = False; return
        try: address = normalize(self.address.text())
        except InvalidAddress:
            self.log.appendPlainText('Enter a valid room address.'); return
        if not self.password.text() or not self.players_dir.text():
            self.log.appendPlainText('An admin password and players folder are required.'); return
        self.host.send(p.BotStart(address, self.password.text(), self.players_dir.text(), self.admin_slot.text() or None))
        self.password.clear(); self.pending_start = True; self.running = True; self.button.setText('Stop bot')

    def selected(self):
        index = self.view.currentIndex()
        row = self.model.rows[index.row()] if index.isValid() else None
        return row

    def pause(self):
        if row := self.selected(): self.host.send(p.BotSetPaused(row['name'], not row['paused']))
    def opt_out(self):
        if row := self.selected(): self.host.send(p.BotSetOptedOut(row['name'], not row['opted_out']))
    def grant_now(self):
        if row := self.selected(): self.host.send(p.BotGrantNow(row['name']))
    def reset_cooldown(self):
        if row := self.selected(): self.host.send(p.BotResetCooldown(row['name']))

    def apply(self, message):
        if isinstance(message, p.BotStatus):
            if message.message == 'Bot ready' and self.pending_start: return
            self.pending_start = False; self.running = message.running
            self.status.setText(message.message); self.button.setText('Stop bot' if self.running else 'Start bot')
        elif isinstance(message, p.BotSlots):
            refresh(self.view, self.model, message.rows, lambda row: row['name'])
        elif isinstance(message, p.BotLog): self.log.appendPlainText(message.line)
        elif isinstance(message, p.BotAdminOutput): self.log.appendPlainText(message.text)
