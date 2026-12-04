package OrderedCalculation {
    private import ScalarValues::*;
    calc def Twice { in x : Integer; return y : Integer = 2 * x; }
    action def Capture {
        inout n : Integer;
        out y : Integer;
        calc c : Twice { in x = n; }
        then assign n := 40;
        then assign y := c.y;
    }
    state def Machine {
        attribute operand : Integer := 3;
        attribute observed : Integer := 0;
        entry; then idle;
        state idle {
            entry action sample : Capture {
                inout n = operand;
                out y = observed;
            }
        }
        state passed;
        transition first idle if operand == 40 and observed == 6 then passed;
    }

    action def Evaluate {
        in x : Integer;
        out y : Integer;
        assign y := Twice(x);
    }
    state def TwoCalls {
        attribute firstResult : Integer := 0;
        attribute secondResult : Integer := 0;
        entry; then idle;
        state idle {
            entry action {
                perform action a : Evaluate { in x = 3; }
                then perform action b : Evaluate { in x = 7; }
                then assign firstResult := a.y;
                then assign secondResult := b.y;
            }
        }
        state passed;
        transition first idle if firstResult == 6 and secondResult == 14 then passed;
    }
}
