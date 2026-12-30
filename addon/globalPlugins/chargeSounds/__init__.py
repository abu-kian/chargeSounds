# -*- coding: utf-8 -*-
# أصوات الشحن: إضافة NVDA تعمل مثل اختصار «صوت الشاحن». تطوير: أبو كيان.

import ctypes
import os
import queue
import threading

import globalPluginHandler
import nvwave
import wx
from logHandler import log

SOUNDS = os.path.join(os.path.dirname(__file__), "sounds")
POLL_MS = 2000


class SYSTEM_POWER_STATUS(ctypes.Structure):
	_fields_ = [
		("ACLineStatus", ctypes.c_ubyte),
		("BatteryFlag", ctypes.c_ubyte),
		("BatteryLifePercent", ctypes.c_ubyte),
		("SystemStatusFlag", ctypes.c_ubyte),
		("BatteryLifeTime", ctypes.c_ulong),
		("BatteryFullLifeTime", ctypes.c_ulong),
	]


def readPower():
	"""يرجع (الشاحن موصول؟، النسبة أو None)، أو None إذا الحالة غير معروفة."""
	status = SYSTEM_POWER_STATUS()
	if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
		return None
	if status.ACLineStatus not in (0, 1):
		return None
	percent = status.BatteryLifePercent
	# 128 تعني لا توجد بطارية، و255 تعني النسبة غير معروفة.
	if percent > 100 or status.BatteryFlag == 128:
		percent = None
	return status.ACLineStatus == 1, percent


class Tracker:
	"""يقرر أي مقطع يشتغل من تغير حالة الشحن."""

	def __init__(self):
		self.plugged = None
		self.percent = None
		self.played = set()

	def update(self, plugged, percent):
		oldPlugged, oldPercent = self.plugged, self.percent
		self.plugged = plugged
		if percent is not None:
			self.percent = percent
		if oldPlugged is None:
			return None
		if plugged != oldPlugged:
			self.played.clear()
			return "C1" if plugged else "C2"
		if percent is None or oldPercent is None:
			return None
		if plugged:
			crossed = [c for level, c in ((95, "C5"), (50, "C4"), (30, "C3")) if oldPercent < level <= percent]
		else:
			crossed = [c for level, c in ((30, "C7"), (50, "C6"), (95, "C8")) if percent < level <= oldPercent]
		if not crossed or crossed[0] in self.played:
			return None
		self.played.update(crossed)
		return crossed[0]


class _PollTimer(wx.Timer):
	def __init__(self, callback):
		super().__init__()
		self._callback = callback

	def Notify(self):
		self._callback()


class GlobalPlugin(globalPluginHandler.GlobalPlugin):
	def __init__(self):
		super().__init__()
		self._tracker = Tracker()
		self._queue = queue.Queue()
		self._player = threading.Thread(target=self._playLoop, name="chargeSounds", daemon=True)
		self._player.start()
		self._check()
		self._timer = _PollTimer(self._check)
		self._timer.Start(POLL_MS)

	def terminate(self):
		self._timer.Stop()
		self._queue.put(None)
		super().terminate()

	def _check(self):
		try:
			state = readPower()
			if state is None:
				return
			clip = self._tracker.update(*state)
			if clip:
				self._queue.put(clip)
		except Exception:
			log.error("chargeSounds: power check failed", exc_info=True)

	def _playLoop(self):
		while True:
			clip = self._queue.get()
			if clip is None:
				return
			try:
				nvwave.playWaveFile(os.path.join(SOUNDS, clip + ".wav"), asynchronous=False)
			except Exception:
				log.error("chargeSounds: could not play %s" % clip, exc_info=True)
