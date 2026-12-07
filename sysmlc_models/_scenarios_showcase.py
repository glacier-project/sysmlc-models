"""Showcase behavior and testbench contracts, independent of target tests."""

from sysmlc_models.validation import (
    ConstraintViolation,
    Entry,
    Input,
    Milestone,
    Scenario,
)

_WORKCELL_REGIONS = (
    (
        "producing::machining::spindle",
        "producing::machining::coolant",
        "producing::machining::monitor",
    ),
)
_REACTOR_REGIONS = (("reacting::agitation", "reacting::ventWatch"),)
_CROSSING_REGIONS = (("closed::bellCycle", "closed::passage"),)

_WORKCELL_START = (
    Entry(0, "cold"),
    Entry(100, "homing::axisX"),
    Entry(400, "homing::axisY"),
    Entry(700, "homing::axisZ"),
    Entry(1000, "homing::done"),
    Entry(1000, "ready"),
)


def _piece(start_ms: int) -> tuple[Entry, ...]:
    """Return the independently timed states of one workcell piece."""
    return tuple(
        Entry(start_ms + offset, "producing::" + state)
        for offset, state in (
            (0, "loadPart"),
            (500, "machining::spindle::spinUp"),
            (500, "machining::coolant::priming"),
            (500, "machining::monitor::watching"),
            (600, "machining::coolant::flowing"),
            (700, "machining::spindle::cutting"),
            (1600, "machining::coolant::done"),
            (1700, "machining::spindle::done"),
            (1800, "machining::monitor::done"),
            (1800, "unloadPart"),
            (2100, "done"),
        )
    )


_RECIPE_VALUES = (
    ("batchTarget", 1),
    ("inflowRate", 60.0),
    ("heatRate", 65.0),
    ("coolRate", 60.0),
    ("drainRate", 60.0),
)
_STATION_HANDSHAKE = (
    "idle",
    "handshake::checkCable",
    "handshake::lockConnector",
    "handshake::done",
    "authorizing",
)
_STATION_CHARGE_PREFIX = (
    *_STATION_HANDSHAKE,
    "authRetry",
    "authorizing",
    "rampUp",
    "rampUp",
    "rampUp",
    "bulk",
    "bulk",
    "bulk",
)


def _testbench_ticks(name: str, horizon: int) -> tuple[int, ...]:
    """Include tester timeouts and plant deadlines through the horizon."""
    if name == "vending-machine":
        # Three successive 100 ms stimuli, then the 5 s reply timeout.
        return (100, 200, 300, 5300)
    if name == "charging-station":
        # Plug at 200 ms, handshake for 300 + 400 ms, deny/grant at
        # 1200/1600 ms. Charge phases (1 s), finishing (500 ms), auth
        # retries (2 s) and the tester timeout (30 s) share this grid.
        return tuple(range(100, horizon + 1, 100))
    return tuple(range(10, horizon + 1, 10))


SHOWCASE_SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        "curing-oven-cycle",
        "showcase/curing-oven",
        "OvenFigure::CuringOven",
        3,
        (
            Entry(0, "operating::loading"),
            Entry(1, "operating::loaded"),
            Entry(2, "cure::heater::heating"),
            Entry(2, "cure::heater::done"),
            Entry(2, "cure::fan::venting"),
            Entry(2, "cure::fan::done"),
            Entry(2, "done"),
        ),
        inputs=(Input(1, "DoorOpen"), Input(2, "Start")),
        attributes=(("mins", 21),),
        backends=("quake", "rosetta"),
        concurrent_entries=True,
        parallel_regions=(("cure::heater", "cure::fan"),),
    ),
    Scenario(
        "traffic-light-pedestrian",
        "showcase/traffic-light",
        "TrafficLight::TrafficLightBehavior",
        6000,
        (
            Entry(0, "showRed"),
            Entry(4000, "showGreen"),
            Entry(5000, "walkRequest"),
            Entry(5000, "showYellow"),
        ),
        ticks_ms=(3999, 4000),
        inputs=(Input(5000, "PedestrianRequest"),),
        backends=("rosetta", "quake", "statix"),
    ),
    Scenario(
        "stopwatch-start-stop",
        "showcase/stopwatch",
        "Stopwatch::StopwatchBehavior",
        4000,
        (
            Entry(0, "stopped"),
            Entry(100, "running"),
            Entry(1100, "running"),
            Entry(2100, "running"),
            Entry(3100, "running"),
            Entry(3500, "stopped"),
        ),
        ticks_ms=(1100, 2100, 3100),
        inputs=(Input(100, "StartCmd"), Input(3500, "StopCmd")),
        attributes=(("elapsed", 3),),
    ),
    Scenario(
        "thermostat-feedback",
        "showcase/thermostat",
        "Thermostat::ThermostatBehavior",
        20000,
        (),
        # Both modes sample temperature on a one-second self-transition.
        ticks_ms=tuple(range(1000, 20001, 1000)),
        backends=("rosetta", "quake", "statix"),
        milestones=(
            Milestone("heating", 0, 0),
            Milestone("idle", 5000, 5000),
            Milestone("heating", 6000, 20000),
        ),
    ),
    Scenario(
        "thermostat-configured-setpoint",
        "showcase/thermostat",
        "Thermostat::ThermostatBehavior",
        11500,
        (),
        ticks_ms=tuple(range(1000, 11001, 1000)),
        states=(*("heating" for _ in range(9)), "idle", "idle", "idle", "idle"),
        overrides=(("setpoint", 23.0), ("hysteresis", 1.0)),
        backends=("rosetta", "quake", "statix"),
    ),
    Scenario(
        "thermostat-invalid-setpoint",
        "showcase/thermostat",
        "Thermostat::ThermostatBehavior",
        1000,
        (),
        overrides=(("setpoint", -10.0),),
        failure=ConstraintViolation(
            "setpointPositive", "Thermostat::ThermostatBehavior"
        ),
    ),
    Scenario(
        "thermostat-driverless-system",
        "showcase/thermostat",
        "Thermostat::thermostatSystem",
        2000,
        (),
        ticks_ms=(1000, 2000),
        kind="part",
        backends=("rosetta", "quake", "statix"),
        milestones=(Milestone("plant::heating", 0, 0),),
    ),
    Scenario(
        "vending-pay-and-select",
        "showcase/vending-machine",
        "VendingMachine::VendingMachineBehavior",
        1000,
        (
            Entry(0, "idle"),
            Entry(100, "idle"),
            Entry(200, "paid"),
            Entry(300, "idle"),
        ),
        inputs=(
            Input(100, "Coin", (("value", 2),)),
            Input(200, "Coin", (("value", 2),)),
            Input(300, "Selection", (("product", "cola"),)),
        ),
        backends=("rosetta", "quake", "statix"),
    ),
    Scenario(
        "workcell-two-piece-batch",
        "showcase/milling-workcell",
        "MillingWorkcell::MillingWorkcellBehavior",
        10000,
        (
            *_WORKCELL_START,
            *_piece(1200),
            *_piece(3300),
            Entry(5400, "announcing"),
            Entry(5400, "ready"),
            Entry(7000, "done"),
        ),
        # Homing advances every 300 ms after PowerOn. Each piece loads
        # for 500 ms, then coolant/spindle/watch timers run concurrently
        # for 1100/1200/1300 ms; unloading takes another 300 ms.
        ticks_ms=(
            400,
            700,
            1000,
            1700,
            1800,
            1900,
            2800,
            2900,
            3000,
            3300,
            3800,
            3900,
            4000,
            4900,
            5000,
            5100,
            5400,
        ),
        inputs=(
            Input(100, "PowerOn"),
            Input(1200, "StartBatch"),
            Input(7000, "Shutdown"),
        ),
        overrides=(("batchSize", 2),),
        backends=("rosetta", "quake", "statix"),
        concurrent_entries=True,
        parallel_regions=_WORKCELL_REGIONS,
    ),
    Scenario(
        "workcell-vibration-retry",
        "showcase/milling-workcell",
        "MillingWorkcell::MillingWorkcellBehavior",
        10000,
        (
            *_WORKCELL_START,
            *(entry for entry in _piece(1200) if entry.time_ms <= 1900),
            Entry(2200, "producing::machining::monitor::tripped"),
            Entry(2200, "faultRecovery"),
            Entry(4200, "triage"),
            *_piece(4200),
            Entry(6300, "announcing"),
            Entry(6300, "ready"),
            Entry(8000, "done"),
        ),
        ticks_ms=(
            400,
            700,
            1000,
            1700,
            1800,
            1900,
            4200,
            4700,
            4800,
            4900,
            5800,
            5900,
            6000,
            6300,
        ),
        inputs=(
            Input(100, "PowerOn"),
            Input(1200, "StartBatch"),
            Input(2200, "VibrationSpike", (("level", 5),)),
            Input(8000, "Shutdown"),
        ),
        overrides=(("batchSize", 1),),
        backends=("rosetta", "quake", "statix"),
        concurrent_entries=True,
        parallel_regions=_WORKCELL_REGIONS,
    ),
    Scenario(
        "batch-reactor-recipe",
        "showcase/batch-reactor",
        "BatchReactor::BatchReactorBehavior",
        20000,
        (
            Entry(0, "idle"),
            Entry(200, "filling"),
            Entry(1200, "filling"),
            Entry(1200, "heating"),
            Entry(2200, "heating"),
            Entry(2200, "reacting::agitation::stirring"),
            Entry(2200, "reacting::ventWatch::watching"),
            Entry(3700, "reacting::agitation::settling"),
            Entry(4700, "reacting::agitation::done"),
            Entry(5200, "reacting::ventWatch::done"),
            Entry(5200, "cooling"),
            Entry(6200, "cooling"),
            Entry(6200, "draining"),
            Entry(7200, "draining"),
            Entry(7200, "done"),
        ),
        # Filling/heating/cooling/draining sample every second. Agitation
        # takes 1500 + 1000 ms, alongside the 3000 ms watchdog window.
        ticks_ms=(1200, 2200, 3700, 4700, 5200, 6200, 7200),
        inputs=(Input(200, "StartRecipe"),),
        overrides=_RECIPE_VALUES,
        backends=("rosetta", "quake", "statix"),
        concurrent_entries=True,
        parallel_regions=_REACTOR_REGIONS,
    ),
    Scenario(
        "batch-reactor-overpressure",
        "showcase/batch-reactor",
        "BatchReactor::BatchReactorBehavior",
        20000,
        (
            Entry(0, "idle"),
            Entry(200, "filling"),
            Entry(1200, "filling"),
            Entry(1200, "heating"),
            Entry(2200, "heating"),
            Entry(2200, "reacting::agitation::stirring"),
            Entry(2200, "reacting::ventWatch::watching"),
            Entry(3000, "reacting::ventWatch::overpressure"),
            Entry(3000, "venting"),
            Entry(4500, "cooling"),
            Entry(5500, "cooling"),
            Entry(5500, "draining"),
            Entry(6500, "draining"),
            Entry(6500, "done"),
        ),
        ticks_ms=(1200, 2200, 4500, 5500, 6500),
        inputs=(
            Input(200, "StartRecipe"),
            Input(3000, "PressureReading", (("bar", 9.5),)),
        ),
        overrides=_RECIPE_VALUES,
        backends=("rosetta", "quake", "statix"),
        concurrent_entries=True,
        parallel_regions=_REACTOR_REGIONS,
    ),
    # Two ramp-up ticks and two bulk ticks give energy=22, temperature=46.
    # Both bulk exit guards hold (energy >= 19.8, temperature >= 45).
    # Either complete branch is permitted; the model gives neither priority.
    Scenario(
        "charging-session-thermal-detour",
        "showcase/charging-station",
        "ChargingStation::ChargingStationBehavior",
        12000,
        (),
        states=(
            *_STATION_CHARGE_PREFIX,
            "cooling",
            "cooling",
            "bulk",
            "topOff",
            "finishing",
            "idle",
        ),
        alternative_states=(
            (*_STATION_CHARGE_PREFIX, "topOff", "finishing", "idle"),
        ),
        ticks_ms=(500, 900, 2600, 3600, 4600, 5600, 6600, 7100),
        inputs=(
            Input(200, "PlugIn"),
            Input(1200, "AuthResult", (("code", 7),)),
            Input(1600, "AuthResult", (("code", 1),)),
        ),
        overrides=(("tempLimit", 45.0), ("coolThreshold", 40.0)),
        backends=("rosetta", "quake", "statix"),
        attributes=(("sessions", 1),),
    ),
    Scenario(
        "charging-auth-exhaustion",
        "showcase/charging-station",
        "ChargingStation::ChargingStationBehavior",
        6000,
        (),
        states=(
            *_STATION_HANDSHAKE,
            "authRetry",
            "authorizing",
            "authRetry",
            "authorizing",
            "authRetry",
            "faulted",
            "idle",
        ),
        ticks_ms=(500, 900, 3200),
        inputs=(
            Input(200, "PlugIn"),
            Input(1200, "AuthResult", (("code", 7),)),
            Input(4000, "AuthResult", (("code", 9),)),
            Input(5000, "Reset"),
        ),
        backends=("rosetta", "quake", "statix"),
    ),
    Scenario(
        "level-crossing-passage",
        "showcase/level-crossing",
        "LevelCrossing::LevelCrossingBehavior",
        7000,
        (
            Entry(0, "open"),
            Entry(300, "securing::warnLights"),
            Entry(700, "securing::bell"),
            Entry(1100, "securing::barrierDown"),
            Entry(1800, "securing::done"),
            Entry(1800, "closed::bellCycle::ringing"),
            Entry(1800, "closed::passage::waiting"),
            Entry(2800, "closed::bellCycle::quiet"),
            Entry(3300, "closed::bellCycle::done"),
            Entry(4000, "closed::passage::done"),
            Entry(4000, "opening::barrierUp"),
            Entry(4700, "opening::lightsOff"),
            Entry(5100, "opening::done"),
            Entry(5100, "open"),
        ),
        # Securing takes 400 + 400 + 700 ms; the bell cycles for
        # 1000 + 500 ms. TrainPassed starts the 700 + 400 ms opening.
        ticks_ms=(700, 1100, 1800, 2800, 3300, 4700, 5100),
        inputs=(Input(300, "TrainApproaching"), Input(4000, "TrainPassed")),
        backends=("rosetta", "quake", "statix"),
        concurrent_entries=True,
        parallel_regions=_CROSSING_REGIONS,
    ),
    Scenario(
        "level-crossing-fault-reset",
        "showcase/level-crossing",
        "LevelCrossing::LevelCrossingBehavior",
        8000,
        (
            Entry(0, "open"),
            Entry(300, "securing::warnLights"),
            Entry(700, "securing::bell"),
            Entry(1100, "securing::barrierDown"),
            Entry(1300, "failSafe"),
            Entry(2500, "open"),
            Entry(3000, "securing::warnLights"),
            Entry(3400, "securing::bell"),
            Entry(3800, "securing::barrierDown"),
            Entry(4500, "securing::done"),
            Entry(4500, "closed::bellCycle::ringing"),
            Entry(4500, "closed::passage::waiting"),
            Entry(5300, "failSafe"),
            Entry(6500, "open"),
        ),
        ticks_ms=(700, 1100, 3400, 3800, 4500),
        inputs=(
            Input(300, "TrainApproaching"),
            Input(1300, "BarrierFault", (("severity", 3),)),
            Input(2500, "Reset"),
            Input(3000, "TrainApproaching"),
            Input(5300, "BarrierFault", (("severity", 1),)),
            Input(6500, "Reset"),
        ),
        backends=("rosetta", "quake", "statix"),
        concurrent_entries=True,
        parallel_regions=_CROSSING_REGIONS,
    ),
    *(
        Scenario(
            f"{name}-testbench",
            f"showcase/{name}",
            element,
            horizon,
            (),
            ticks_ms=_testbench_ticks(name, horizon),
            kind="part",
            backends=("rosetta", "quake", "statix"),
            milestones=(Milestone("tb::done", 0, deadline),),
            forbidden_states=("tb::fail",),
        )
        for name, element, horizon, deadline in (
            ("traffic-light", "TrafficLight::trafficLightSystem", 21000, 20000),
            ("stopwatch", "Stopwatch::stopwatchSystem", 14000, 13500),
            (
                "vending-machine",
                "VendingMachine::vendingMachineSystem",
                6000,
                5300,
            ),
            ("microwave", "Microwave::microwaveSystem", 6000, 5100),
            (
                "milling-workcell",
                "MillingWorkcell::millingWorkcellSystem",
                22000,
                21200,
            ),
            ("batch-reactor", "BatchReactor::batchReactorSystem", 40000, 30200),
            (
                "charging-station",
                "ChargingStation::chargingStationSystem",
                32000,
                31600,
            ),
            (
                "level-crossing",
                "LevelCrossing::levelCrossingSystem",
                15000,
                14000,
            ),
        )
    ),
)
