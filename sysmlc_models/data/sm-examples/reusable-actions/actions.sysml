package ReusableActions {
    private import ScalarValues::*;
    item def Reading { attribute value : Integer; }

    action def Compute {
        attribute scratch : Integer := x;
        in x : Integer;
        out y : Integer;
        action finish assign y := scratch;
        action calculate assign scratch := scratch + x + 1;
        first start then calculate;
        first calculate then finish;
        first finish then done;
    }

    action def Update {
        inout n : Integer;
        perform action inner : Compute { in x = n; }
        then assign n := inner.y;
    }

    state def Machine {
        attribute count : Integer := 0;
        in attribute seed : Integer default 7;
        attribute n : Integer := 0;
        attribute scratch : Integer := 90;
        attribute firstOutput : Integer := 0;
        attribute result : Integer := 0;
        attribute phase : Integer := 0;
        port p;
        action initialize { assign count := 5; then assign n := seed; }
        action computePair {
            perform action a : Compute { in x = count; out y = firstOutput; }
            then perform action b : Compute { in x = n; }
            then assign result := 100 * a.y + b.y;
        }
        action applyEffect {
            perform computePair;
            then assign phase := 10 * phase + 3;
            then send new Reading(result) to p;
        }
        action leave { assign phase := 10 * phase + 2; }

        entry; then idle;
        state idle {
            entry initialize;
            do action update : Update { inout n = Machine::n; }
            exit leave;
        }
        state receiving {
            entry assign phase := 10 * phase + 4;
        }
        state passed;
        transition first idle if count == 5 and n == 2 * seed + 1 do applyEffect then receiving;
        transition first receiving accept r : Reading via p
            if r.value == result and result == 1103 + 4 * seed and firstOutput == 11 and phase == 234 and scratch == 90 then passed;
    }

    state def Inline {
        attribute count : Integer := 0;
        in attribute seed : Integer default 7;
        attribute n : Integer := 0;
        attribute scratch : Integer := 90;
        attribute firstOutput : Integer := 0;
        attribute result : Integer := 0;
        attribute phase : Integer := 0;
        port p;
        entry; then idle;
        state idle {
            entry action { assign count := 5; then assign n := seed; }
            do assign n := 2 * n + 1;
            exit assign phase := 10 * phase + 2;
        }
        state receiving { entry assign phase := 10 * phase + 4; }
        state passed;
        transition first idle if count == 5 and n == 2 * seed + 1 do action {
            assign firstOutput := 2 * count + 1;
            then assign result := 100 * firstOutput + (2 * n + 1);
            then assign phase := 10 * phase + 3;
            then send new Reading(result) to p;
        } then receiving;
        transition first receiving accept r : Reading via p
            if r.value == result and result == 1103 + 4 * seed and firstOutput == 11 and phase == 234 and scratch == 90 then passed;
    }

    state def SenderBehavior {
        port txPort;
        action transmit {
            in x : Integer;
            send new Reading(x) via txPort;
        }
        entry; then idle;
        state idle;
        state sent;
        transition first idle do transmit { in x = 42; } then sent;
    }
    state def ReceiverBehavior {
        port rxPort;
        attribute received : Integer := 0;
        entry; then waiting;
        state waiting;
        state arrived;
        state delivered;
        transition first waiting accept r : Reading via rxPort
            do assign received := r.value then arrived;
        transition first arrived if received == 42 then delivered;
    }
    part def Sender { port txPort; exhibit state : SenderBehavior; }
    part def Receiver { port rxPort; exhibit state : ReceiverBehavior; }
    part connected {
        part sender : Sender;
        part receiver : Receiver;
        interface sender.txPort to receiver.rxPort;
    }
}
