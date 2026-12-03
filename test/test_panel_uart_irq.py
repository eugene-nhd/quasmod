"""The physical panel can fill its RX ring while a ColdFire critical section runs."""
from pathlib import Path
from unittest.mock import Mock


def test_panel_rx_honors_mask_and_delivers_pending_bytes_once(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from emulib.panel_irq import PanelReceiver

    cpu, intc = Mock(), Mock()
    cpu.raise_vector.return_value = True
    intc.level.return_value = 2
    vector, status_register = 154, object()
    rx = PanelReceiver(cpu, intc, vector, status_register)

    cpu.uc.reg_read.return_value = 7 << 8
    rx.raise_vector(vector)
    cpu.uc.reg_read.return_value = 2 << 8
    rx.raise_vector(vector)  # The ISR will drain both messages from the DMA ring.
    cpu.uc.reg_read.return_value = 0
    intc.level.return_value = None
    rx.service(100)
    cpu.raise_vector.assert_not_called()
    assert rx.step(100) > 0

    intc.level.return_value = 2
    rx.service(350)
    rx.service(600)
    cpu.raise_vector.assert_called_once_with(vector, level=2)
    assert rx.step(600) is None

    cpu.raise_vector.reset_mock()
    rx.raise_vector(vector)
    cpu.raise_vector.assert_called_once_with(vector, level=2)
