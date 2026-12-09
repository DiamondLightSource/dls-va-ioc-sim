"""A constant, healthy stand-in for one PLC interlock - NX102_interlock.vdb.

On the real IOC every value here is read from the PLC over EtherIP: the 16
interlock bits from `$(tag).Raw/Latched/Initial[$(tagidx)]`, the description
of each bit from `B00_Desc`..`B15_Desc`, and the interface type from
`Interfc`.  There is no PLC here, so the simulation publishes what a healthy
interlock reads: every bit 1 (65535, which is what the template's own
AUTORESET and LATILKCALC test for as "all OK"), Healthy, and descriptions
"bit0" .. "bit15".

The point of building it at all is :INTERFACE.  Screens read it to decide
whether to draw the interlock button and a Reset, and with no record behind it
the button is not drawn.  It is 0, "Resettable Ilk", the usual vacuum
interlock.

Nothing is stepped on a timer and nothing is wired to the vacuum model: an ion
pump that stops does not trip its interlock.  :RESET is accepted and does
nothing, since nothing is ever latched.

The mbbiDirect records (:ILK, :INIILK, :RAWILK) are built as longin: softioc
has no mbbiDirect builder, and the value a client reads is the same number.
"""

from softioc import builder

ALL_HEALTHY = 0xFFFF
BITS = 16

INTERFACE_STATES = ("Resettable Ilk", "Status Only Ilk")
INTERFACE_RESETTABLE = 0

ILKSTA_STATES = (("Failed", "MAJOR"), ("Healthy", "NO_ALARM"))
LATILKSTA_STATES = (("Failed", "MAJOR"), ("Run Ilks OK", "NO_ALARM"))
HEALTHY = 1


def bitDescription(bit):
    return f"bit{bit}"


class interlockRecord:
    """One NX102_interlock instance, every value constant and healthy.

    `prefix` is the template's $(device)$(interlock) - the SR-VA cells write
    the whole thing into `device`, e.g. SR03S-VA-IONP-01:MPS_ILK.  `desc` is
    the template's own macro, written to :NAME.
    """

    def __init__(self, prefix, desc=""):
        builder.SetDeviceName(prefix)
        self.prefix = prefix

        self.namePV = builder.stringOut(
            "NAME", DESC="Name of interlock", initial_value=desc
        )

        self.interfaceRawPV = builder.aIn(
            "INTERFACE:RAW", initial_value=INTERFACE_RESETTABLE
        )
        self.interfacePV = builder.mbbIn(
            "INTERFACE", *INTERFACE_STATES, initial_value=INTERFACE_RESETTABLE
        )

        self.latchedPV = builder.longIn(
            "ILK", DESC="Latched Interlocks", initial_value=ALL_HEALTHY
        )
        self.initialPV = builder.longIn(
            "INIILK", DESC="Initial Interlock", initial_value=ALL_HEALTHY
        )
        self.rawPV = builder.longIn(
            "RAWILK", DESC="Current Interlocks", initial_value=ALL_HEALTHY
        )

        self.bitPVs = []
        self.descriptionPVs = []
        for bit in range(BITS):
            text = bitDescription(bit)
            # The real template's :FAN copies the description into ZNAM and
            # ONAM, so the bit reads as its description either way and its
            # severity says which.
            self.bitPVs.append(
                builder.boolIn(
                    f"ILK{bit}",
                    ZNAM=text,
                    ONAM=text,
                    ZSV="MAJOR",
                    OSV="NO_ALARM",
                    DESC=f"Interlock {bit}",
                    initial_value=1,
                )
            )
            self.descriptionPVs.append(
                builder.stringIn(
                    f"ILK{bit:02d}:DESC",
                    DESC=f"Description of Interlock Bit {bit}",
                    initial_value=text,
                )
            )

        self.statusPV = builder.mbbIn(
            "ILKSTA", *ILKSTA_STATES, DESC="Interlock Status", initial_value=HEALTHY
        )
        self.latchedStatusPV = builder.mbbIn(
            "LATILKSTA",
            *LATILKSTA_STATES,
            DESC="Open Interlock Status",
            initial_value=HEALTHY,
        )

        self.resetPV = builder.aOut(
            "RESET",
            DESC="Write number to a tag on PLC",
            always_update=True,
            initial_value=2,
        )
