package EnumActions {
    private import ScalarValues::*;
    enum def Mode { idle; active; }
    enum def Label :> String { off = "off"; on = "on"; }

    action def SwitchMode {
        in nextMode : Mode;
        inout current : Mode;
        out previous : Mode;
        attribute saved : Mode := current;
        assign current := nextMode;
        then assign previous := saved;
    }

    action def CheckLabel {
        in label : Label;
        out matches : Boolean;
        attribute saved : Label := label;
        assign matches := saved == Label::on;
    }

    state def Machine {
        attribute currentMode : Mode := Mode::idle;
        attribute oldMode : Mode := Mode::active;
        attribute passedChecks : Boolean := false;
        entry; then working;
        state working {
            entry action {
                perform action change : SwitchMode {
                    in nextMode = Mode::active;
                    inout current = currentMode;
                    out previous = oldMode;
                }
                then perform action checkLabel : CheckLabel { in label = Label::on; }
                then assign passedChecks := checkLabel.matches and change.previous == Mode::idle;
            }
        }
        state passed;
        transition first working if passedChecks and currentMode == Mode::active and oldMode == Mode::idle then passed;
    }
}
