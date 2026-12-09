"""A generated instance really does build its records.

Everything here runs in a subprocess.  softioc's record builder is global
state - a name can only be created once in a process, and LoadDatabase
consumes the recordset - so an in-process test could only ever build one
instance, and would poison anything that ran after it.

The check that matters is the one this framework has always relied on: build
the database, and diff it.  For a change to how an instance is *assembled* the
diff has to be empty, which is a far stronger statement than "it starts".
There is deliberately no assertion on the number of records - that only
tripwires whichever instance happened to be built, and goes stale the moment
anyone adds a device.
"""

import os
import re
import subprocess
import sys

import pytest


def cli(*arguments, cwd):
    return subprocess.run(
        [sys.executable, "-m", "dls_va_ioc_sim", *arguments],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )


@pytest.fixture
def generated(cellXml, tmp_path):
    """One generated instance, in a directory of its own."""
    cli("generate", str(cellXml), "99", cwd=tmp_path)
    return tmp_path / "sr99c-va-ioc-01.py"


def test_the_instance_builds_its_records(generated, tmp_path):
    database = tmp_path / "out.db"
    result = cli("dbdump", generated.name, str(database), cwd=tmp_path)

    assert database.exists()
    assert "records ->" in result.stdout
    text = database.read_text()
    # The three layers all reached the database.
    assert "SR99A-VA-IONP-01" in text
    assert "SR99C-VA-GIONP-01" in text
    assert "SR99C-VA-SPACE-01" in text


def records(database):
    """{record name: {field: value}} for a dumped database."""
    blocks = re.findall(
        r'^record\(\w+,\s*"([^"]+)"\)\n\{(.*?)^\}',
        database.read_text(),
        re.M | re.S,
    )
    return {
        name: dict(re.findall(r'field\((\w+),\s*"([^"]*)"\)', body))
        for name, body in blocks
    }


# Which record and field of a space names each of its five groups, and what
# the link reads off it.  This is space.template, and it is the whole of what
# a real IOC writes down about which devices a space covers - there is no
# record holding the group names, so anything working that out has to read
# these.  Read it against the macros at the top of space.template.
SPACE_LINKS = {
    "ionp": ("IONPSTA", "INPA", "STA"),
    "img": ("IMGSTA", "INPA", "STA"),
    "valve": ("VALVESTA", "INPA", "STA"),
    "gauge": ("P", "INP", "P"),
    "pirg": ("CTL:SP", "INP", "CTL:SP"),
}

# The same thing one layer down: which record of each group template carries
# the member list, and what it reads off each member.  A group publishes no
# record naming its members either, so these `sel` records' INPA..INPH are the
# whole of what a real IOC says about which devices a group covers.  Read it
# against mks937bImgGroup.template, mks937bPirgGroup.template,
# digitelMpcIonpGroup.template and dlsPLC_vacValveGroup.vdb - the 937A group
# templates this framework builds from carry the identical records.
#
# The gauge groups are not here: mks937aGaugeGroup names its members in :SEL,
# :PLOG and :NWRSEL, which are aggregated in Python like the rest.
GROUP_LINKS = {
    "img": [("SELSTA", "STA MS")],
    "pirg": [("SELSTA", "STA")],
    "ionp": [("MAXSTA", "STA MS"), ("MINSTA", "STA MS")],
    "valve": [("MINSTA", "STA MS"), ("MAXSTA", "STA MS")],
}

# INP, and the eight a `sel` or a `calc` fans in over.
LINK_FIELDS = ("INP",) + tuple(f"INP{slot}" for slot in "ABCDEFGH")


def test_a_space_says_which_groups_it_covers_where_the_real_ioc_does(
    cellXml, generated, tmp_path
):
    """The five macros, read back off the link fields the template puts them in.

    A space is pure aggregation and publishes nothing naming its groups, so
    the links are the only record of them - which is how a script walking a
    real cell finds out what a space is made of.  Simulating that means
    building the links, not copying values in Python, and it means they have
    to be the *same* fields: this asserts each one against the group the
    builder XML declares, so a link moved to a PV of its own would fail here.
    """
    from dls_va_ioc_sim.builder_xml import parseXml

    declarations = parseXml(cellXml, cell="99").spaces
    assert declarations, "the fixture cell should declare spaces"

    database = tmp_path / "spaces.db"
    cli("dbdump", generated.name, str(database), cwd=tmp_path)
    built = records(database)

    for space in declarations:
        for kind, (record, field, read) in SPACE_LINKS.items():
            link = built[f"{space.prefix}:{record}"][field]
            assert link.split()[0] == f"{space.groups[kind]}:{read}", (
                f"{space.prefix}:{record}.{field} should name the {kind} group"
            )


def test_a_group_says_which_devices_it_covers_where_the_real_ioc_does(
    cellXml, generated, tmp_path
):
    """Every member, in the eight slots the template has, padded as it pads.

    A group aggregates in Python, so these `sel` records are worked out twice
    over and exist only for their links - which makes it worth saying what
    would break if they drifted: a screen listing a group's members reads
    INPA..INPH off the real IOC, so all eight have to be filled, in the order
    the XML fills them, with the padding repeating the last member.  An unset
    slot is not merely undiscoverable, it is a constant reading 0 that a "Low
    Signal" sel picks in preference to any real valve.
    """
    from dls_va_ioc_sim.builder_xml import parseXml

    declarations = parseXml(cellXml, cell="99").groups
    assert declarations, "the fixture cell should declare groups"

    database = tmp_path / "groups.db"
    cli("dbdump", generated.name, str(database), cwd=tmp_path)
    built = records(database)

    checked = 0
    for group in declarations:
        for record, read in GROUP_LINKS.get(group.kind, []):
            fields = built[f"{group.prefix}:{record}"]
            links = [f"{member}:{read}" for member in group.members]
            links += links[-1:] * (8 - len(links))
            assert [fields[field] for field in LINK_FIELDS[1:]] == links, (
                f"{group.prefix}:{record} should name the members "
                f"{group.kind} group declares"
            )
            checked += 1

    assert checked, "the fixture cell should build groups that name their members"


def test_every_link_in_the_database_names_a_record_the_ioc_builds(generated, tmp_path):
    """A link naming nothing is silent: EPICS makes it a channel access link,
    it never connects, and the record sits INVALID with no build time error.
    So every input link in the database is resolved against that same
    database - which is what catches a space or a group that stops building
    the record another one reads off it."""
    database = tmp_path / "links.db"
    cli("dbdump", generated.name, str(database), cwd=tmp_path)
    built = records(database)

    dangling, checked = [], 0
    for name, fields in built.items():
        for field, value in fields.items():
            if field not in LINK_FIELDS:
                continue
            target = value.split()[0]
            # An `@name` is device support, not a link - it is how softioc
            # addresses the Python object behind a record it builds itself.
            # A constant, as :PSTA's INPB is, links to nothing either.
            if target.startswith("@") or re.fullmatch(r"[-+.0-9eE]+", target):
                continue
            checked += 1
            if target not in built:
                dangling.append(f"{name}.{field} -> {target}")

    assert checked, "the fixture cell should build records with input links"
    assert not dangling, "links naming no record: " + ", ".join(dangling)


def test_the_rack_and_the_plc_reach_the_database(generated, tmp_path):
    """None of these is a vacuum device and none of them ticks, so the only
    thing that can go wrong is that they are not built at all - which is
    exactly what a screen full of white boxes is."""
    database = tmp_path / "rack.db"
    cli("dbdump", generated.name, str(database), cwd=tmp_path)
    text = database.read_text()

    for name in (
        'record(bi, "SR99C-VA-VLVCC-01:PLCHEALTHY")',
        'record(bi, "SR99C-VA-FANC-03:STA")',
        'record(bi, "SR99C-VA-PSU-02:STA")',
        'record(ai, "SR99C-VA-PSU-01:2:VOLTAGE")',
        'record(ao, "SR99A-VA-RGA-02:PWRC")',
    ):
        assert name in text


def test_a_diamond_two_cell_builds_its_own_rack_and_its_rga_heads(d2CellXml, tmp_path):
    """The other rack file, end to end.  D2 moves the power cycle lines onto
    RGA-01 in a straight and two girder domains, and declares its heads as
    rgamv2 rather than rga - which is the only fixture that builds an
    rgaRecord at all."""
    cli("generate", str(d2CellXml), "99", cwd=tmp_path)
    database = tmp_path / "d2.db"
    cli("dbdump", "sr99c-va-ioc-01-d2.py", str(database), cwd=tmp_path)
    text = database.read_text()

    for name in (
        'record(ao, "SR99S-VA-RGA-01:PWRC")',
        'record(ao, "SR99SM-VA-RGA-01:PWRC")',
        'record(ao, "SR99MS-VA-RGA-01:PWRC")',
        'record(longin, "SR99MS-VA-RGA-01:STA")',
        'record(bi, "SR99C-VA-FANC-01:STA")',
        'record(ai, "SR99C-VA-PSU-02:2:VOLTAGE")',
    ):
        assert name in text

    # The pre-D2 heads are not built for a D2 cell.
    assert "SR99A-VA-RGA-02:PWRC" not in text


def test_a_diamond_two_cell_builds_its_mps_interlocks(d2CellXml, tmp_path):
    """dlsPLC.NX102_interlock, constant and healthy.  :INTERFACE is what a
    screen needs to draw the interlock button at all; the device is written
    whole into `device`, so the PVs hang off the ion pump's name."""
    cli("generate", str(d2CellXml), "99", cwd=tmp_path)
    database = tmp_path / "d2.db"
    cli("dbdump", "sr99c-va-ioc-01-d2.py", str(database), cwd=tmp_path)
    text = database.read_text()

    for name in (
        'record(mbbi, "SR99S-VA-IONP-01:MPS_ILK:INTERFACE")',
        'record(longin, "SR99S-VA-IONP-01:MPS_ILK:RAWILK")',
        'record(stringin, "SR99S-VA-IONP-01:MPS_ILK:ILK15:DESC")',
        'record(mbbi, "SR99MS-VA-IONP-82:MPS_ILK:ILKSTA")',
    ):
        assert name in text


def test_the_power_cycle_lines_land_on_heads_the_cell_declares(d2CellXml, tmp_path):
    """The check on the Diamond-II macro defaults, taken off the cell itself.

    `common.xml` writes its three RGA power cycle devices in full, so what
    `commonRecord` builds is a fact.  `commonD2.xml` writes them through
    `$(straight1)`, `$(girder1)` and `$(girder2)`, which the cell XML does not
    quote - they come from the builder class it expands through, and what
    `commonD2Record` defaults them to is a statement about that class.

    A wrong default is invisible: it builds three perfectly good records for
    heads that do not exist, on a screen that then shows three dead buttons.
    So rather than assert the names this framework chose, assert that every
    `:PWRC` it built belongs to an RGA head *the same XML declares*.
    """
    from dls_va_ioc_sim.builder_xml import parseXml

    declared = {
        rga.prefix for rga in parseXml(d2CellXml, cell="99").devicesOfKind("rga")
    }
    assert declared, "the D2 fixture should declare rgamv2 heads"

    cli("generate", str(d2CellXml), "99", cwd=tmp_path)
    database = tmp_path / "heads.db"
    cli("dbdump", "sr99c-va-ioc-01-d2.py", str(database), cwd=tmp_path)

    powerCycled = set(re.findall(r'record\(ao, "(\S+):PWRC"\)', database.read_text()))

    assert powerCycled, "a D2 rack should build power cycle lines"
    assert powerCycled <= declared, (
        "the rack drives heads this cell does not declare: "
        + ", ".join(sorted(powerCycled - declared))
        + " - the $(straight1)/$(girder1)/$(girder2) defaults in rack_records "
        "disagree with the builder class"
    )


def test_the_database_is_the_same_every_time(generated, tmp_path):
    """The check the framework is verified with: assembly must be
    deterministic, byte for byte, or a before/after diff means nothing."""
    first, second = tmp_path / "first.db", tmp_path / "second.db"
    cli("dbdump", generated.name, str(first), cwd=tmp_path)
    cli("dbdump", generated.name, str(second), cwd=tmp_path)

    # The first line carries the time the file was written.
    assert first.read_text().splitlines()[1:] == second.read_text().splitlines()[1:]


def test_a_regenerated_instance_builds_the_same_database(cellXml, generated, tmp_path):
    """Regenerating from the same XML must not move a record."""
    before = tmp_path / "before.db"
    cli("dbdump", generated.name, str(before), cwd=tmp_path)

    cli("generate", str(cellXml), "99", "--force", cwd=tmp_path)
    after = tmp_path / "after.db"
    cli("dbdump", generated.name, str(after), cwd=tmp_path)

    assert before.read_text().splitlines()[1:] == after.read_text().splitlines()[1:]


def test_a_layout_leaving_a_device_off_a_volume_is_refused(generated):
    """The bug that bit twice before attachLayout checked for it: a gauge on
    no volume keeps volume = None, raises on its first tick, the dispatcher
    swallows it, and the rest of that controller stops updating in silence."""
    source = generated.read_text()
    marker = "    gauges=["
    assert marker in source, "the generated layout should place gauges"

    # Drop the first gauge from the volume it was placed on.
    head, _, tail = source.partition(marker)
    firstGauge, _, rest = tail.partition(", ")
    generated.write_text(head + marker + rest)

    result = subprocess.run(
        [sys.executable, "-m", "dls_va_ioc_sim", "dbdump", generated.name, "out.db"],
        cwd=generated.parent,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "on no volume" in result.stderr
    assert firstGauge.strip('"') in result.stderr


def test_the_instance_is_the_only_file_written_and_it_can_be_run(generated):
    """There is no launcher beside it any more: the shebang and the PEP 723
    header are what start it, so the file has to be executable and has to name
    the package it needs."""
    assert [path.name for path in generated.parent.iterdir()] == [generated.name]

    assert os.access(generated, os.X_OK), "an instance has to run"
    lines = generated.read_text().splitlines()
    assert lines[0] == "#!/usr/bin/env -S uv run --script"
    assert lines[1] == "# /// script"
    assert any(line.startswith('# dependencies = ["dls-va-ioc-sim') for line in lines)


# The other way in: parsed_ioc builds the same devices at start up rather than
# writing a file, which is what `dls-va-ioc-sim run` is.  It goes through the
# same parseXml as the generator, so the two cannot drift - this is the check
# that it still builds.
PARSED = """
import sys
from dls_va_ioc_sim.parsed_ioc import iocFromXml
from dls_va_ioc_sim.vacuum_model import gate, vacuumLayout, vacuumVolume

ioc = iocFromXml(sys.argv[1], cell="99")
namespace = {"gate": gate, "vacuumLayout": vacuumLayout,
             "vacuumVolume": vacuumVolume}
exec(compile(ioc.layoutTemplate(), "<layout>", "exec"), namespace)
ioc.attach(namespace["vacuum"])

devices = ioc.tickList()
print("devices", len(devices))
print("layout first", devices[0] is ioc.layout)
print("every device has a prefix", all(hasattr(d, "prefix") for d in devices))
# One tick, to prove every device can actually read its volume.
for device in devices:
    device.tick(1.0)
print("ticked")
"""


def test_the_start_up_parse_builds_and_ticks(cellXml, tmp_path):
    script = tmp_path / "parsed.py"
    script.write_text(PARSED)

    result = subprocess.run(
        [sys.executable, str(script), str(cellXml)],
        capture_output=True,
        text=True,
        cwd=tmp_path,
    )
    assert result.returncode == 0, result.stderr
    assert "layout first True" in result.stdout
    assert "every device has a prefix True" in result.stdout
    assert "ticked" in result.stdout


def test_the_start_up_parse_refuses_a_layout_with_a_device_left_off(cellXml, tmp_path):
    script = tmp_path / "bad.py"
    script.write_text("""
import sys
from dls_va_ioc_sim.parsed_ioc import iocFromXml
from dls_va_ioc_sim.vacuum_model import vacuumLayout, vacuumVolume

ioc = iocFromXml(sys.argv[1], cell="99")
# A layout with one empty volume: every pump and gauge is left off it.
ioc.attach(vacuumLayout(vacuumVolume("everything", litres=10.0, gasLoad=1e-7)))
""")

    result = subprocess.run(
        [sys.executable, str(script), str(cellXml)],
        capture_output=True,
        text=True,
        cwd=tmp_path,
    )
    assert result.returncode != 0
    assert "on no volume" in result.stderr
