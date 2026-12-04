from __future__ import annotations

from dataclasses import dataclass, field

from app.core.config import Config
from app.core.db import Database
from app.core.events import EventBus
from app.core.hub import ChannelHub
from app.core.records import AuditLog, ConfirmationService, NotificationService
from app.core.settings import SettingsStore
from app.modules.ai.service import AiService
from app.modules.game.manager import GameManager
from app.modules.hardware.collector import HardwareService
from app.modules.network.probe import NetworkLimiter
from app.modules.voice.service import VoiceService


@dataclass
class AppContext:
    config: Config
    db: Database
    bus: EventBus
    hub: ChannelHub
    settings: SettingsStore
    confirmations: ConfirmationService
    notifications: NotificationService
    audit: AuditLog
    hardware: HardwareService
    game: GameManager
    ai: AiService
    voice: VoiceService
    network_limits: NetworkLimiter
    nvd_last_request: list[float] = field(default_factory=list)
    started_at: str = ""
