package OvenFigure {
    private import ScalarValues::*;

    item def DoorOpen;
    item def Start;

    state def CuringOven {
        attribute mins : Integer := 0;
        entry; then operating;

        state operating {
            state loading;
            state loaded;
            entry; then loading;
            transition first loading accept DoorOpen then loaded;
        }
        state fault;
        transition interlock first operating accept DoorOpen then fault;

        state standby;
        transition normal first operating accept Start
            if mins >= 0 do assign mins := mins + 10 then cure;
        transition coldStart first operating accept Start
            if mins == 0 do assign mins := mins + 20 then cure;
        transition noCycle first operating accept Start then standby;

        state cure parallel {
            state heater {
                state heating;
                entry assign mins := mins * 2; then heating;
                transition first heating then done;
            }
            state fan {
                state venting;
                entry assign mins := mins + 1; then venting;
                transition first venting then done;
            }
        }
        transition first cure then done;
    }
}
