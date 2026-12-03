"""A front-panel RX interrupt shares the ColdFire's priority mask with its timers."""


class PanelReceiver:
    """Allow digikit to write the real DMA ring while honoring the guest interrupt mask."""

    def __init__(self, machine, intc, vector, status_register):
        self.machine = machine
        self.uc = machine.uc
        self.intc = intc
        self.vector = vector
        self.status_register = status_register
        self.pending = False

    def raise_vector(self, vector):
        if vector != self.vector:
            raise ValueError(f"Unexpected panel interrupt {vector}")
        # Every byte is already in the DMA ring. The ISR drains all unread bytes.
        self.pending = True
        self.service(0)

    def step(self, now, remaining=None):
        # Recheck the CPU mask promptly while data is queued; leave normal
        # timer deadlines untouched once the ISR is delivered.
        return 250 if self.pending else None

    def service(self, now):
        if self.pending:
            priority = self.intc.level(self.vector)
            mask = (self.uc.reg_read(self.status_register) >> 8) & 7
            if priority is not None and priority > mask:
                self.pending = not self.machine.raise_vector(self.vector, level=priority)
