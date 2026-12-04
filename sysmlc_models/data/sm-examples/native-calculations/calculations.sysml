package NativeCalculations {
    private import ScalarValues::*;
    private import ISQ::DurationValue;
    private import Time::TimeInstantValue;
    private import SI::s;

    calc def twice {
        in x : Integer;
        return y : Integer = 2 * x;
    }
    calc def affine {
        in x : Integer;
        attribute doubled : Integer default = twice(x);
        return y : Integer;
        doubled + 1
    }
    calc def digits {
        in x : Integer;
        in y : Integer;
        return : Integer = 10 * x + y;
    }
    calc def moment {
        in x : Integer;
        return : TimeInstantValue = (3 * x) [s];
    }
    calc def choose {
        in enabled : Boolean;
        in x : Integer;
        return : Integer = if enabled ? affine(x) else 0;
    }

    calc def factorial {
        in n : Integer;
        return : Integer = if n <= 1 ? 1 else n * factorial(n - 1);
    }

    state def Machine {
        attribute constantResult : Integer = factorial(4);
        attribute operand : Integer := 3;
        attribute initialResult : Integer := affine(inputValue);
        attribute span : DurationValue := twice(inputValue) [s];
        attribute inputValue : Integer := 7;
        attribute entryResult : Integer := 0;
        attribute exitResult : Integer := 0;
        attribute effectResult : Integer := 0;
        attribute namedResult : Integer := 0;
        attribute activationResult : Integer := 0;
        calc current : affine { in x = inputValue; return y; }
        assert constraint currentValue { affine(inputValue) == 2 * inputValue + 1 }
        entry; then setup;
        state setup {
            entry assign entryResult := affine(inputValue);
            do assign inputValue := 8;
            exit assign exitResult := current.y;
        }
        transition first setup accept after 1 [s]
            if choose(true, inputValue) == 17
            do assign operand := digits(y = 5, x = 0) then waiting;
        state waiting {
            entry assign namedResult := digits(y = 2, x = 7);
        }
        transition first waiting accept after twice(operand) [s]
            do assign effectResult := choose(true, inputValue) then reached;
        state reached {
            attribute localSample : Integer := affine(inputValue);
            attribute nextSample : Integer := localSample + 1;
            entry assign activationResult := nextSample;
        }
        transition first reached accept at moment(operand) if reached.nextSample == 18 then checking;
        state checking;
        transition first checking accept when choose(true, inputValue) == 17 then passed;
        state passed;
    }

    state def RootMachine {
        in attribute inputValue : Integer default 7;
        attribute initialResult : Integer := affine(inputValue);
        attribute doubledResult : Integer := twice(initialResult);
        assert constraint ordered { initialResult < doubledResult }
        attribute constantResult : Integer = factorial(4);
        attribute operand : Integer := 3;
        attribute entryResult : Integer := 0;
        attribute exitResult : Integer := 0;
        attribute namedResult : Integer := 0;
        attribute effectResult : Integer := 0;
        calc current : affine { in x = operand; return y; }
        entry; then setup;
        state setup {
            entry assign entryResult := affine(inputValue);
            do assign operand := 5;
            exit assign exitResult := current.y;
        }
        transition first setup accept after twice(operand) [s]
            if choose(true, operand) == 11
            do assign namedResult := digits(y = 2, x = operand) then waiting;
        state waiting { entry assign operand := 8; }
        transition first waiting accept at moment(5)
            if affine(operand) == 17 then checking;
        state checking;
        transition first checking accept when passes(operand - 8)
            do assign effectResult := choose(true, operand) then passed;
        state passed;
    }

    item def Sample { attribute number : Integer; }
    calc def safe {
        in x : Integer;
        attribute ratio : Real = 1.0 / (x - 3);
        return : Real = if x == 3 ? 10.0 else ratio;
    }
    calc def passes {
        in x : Integer;
        attribute inverse : Real = 1.0 / x;
        return : Boolean = (x == 0) or (inverse > 0);
    }
    state def Payload {
        port commPort;
        attribute operand : Integer := 3;
        attribute result : Integer := 0;
        attribute ratio : Real := 0.0;
        calc local { return y : Integer = twice(operand); }
        calc linked : affine { in x = local.y; attribute :>> doubled = 3*x; }
        entry; then idle;
        state idle;
        state armed;
        state passed;
        transition first idle do send new Sample(7) to commPort then armed;
        transition first armed accept sample : Sample via commPort
            if affine(sample.number) == 15 and passes(operand - 3)
            do action {
                assign result := digits(x = sample.number, y = linked.y);
                then assign ratio := safe(operand);
            } then passed;
    }

    state def Backed {
        attribute supplied : Integer := affine(7);
        attribute nested : Integer := choose(true, 7);
        calc selected : affine { in x = 7; attribute :>> doubled = 3*x; }
        attribute projected : Integer := selected.y;
        attribute associated : Integer := 0;
        entry; then waiting;
        state waiting {
            entry assign associated := digits(y = 2, x = 7);
        }
        transition first waiting accept after affine(1) [s] then passed;
        state passed;
    }

    state def Checked {
        attribute x : Integer := 7;
        assert constraint belowLimit { affine(x) < 17 }
        entry; then waiting;
        state waiting;
        state changed;
        transition first waiting accept after 1 [s] do assign x := 8 then changed;
    }
}
