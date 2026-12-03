#ifndef FURUTA_PHYSICS_H
#define FURUTA_PHYSICS_H

#include "furuta_pendulum/pendulum_simulation_machine.h"
#include "furuta_pendulum/pendulum_controller_machine.h"

typedef furuta_pendulum_pendulum_simulation_pendulum_state_t
    furuta_pendulum_pendulum_state_t;
typedef furuta_pendulum_pendulum_controller_angle_reading_t
    furuta_pendulum_angle_reading_t;

double restrict_angle(double theta);
furuta_pendulum_pendulum_state_t step(
    furuta_pendulum_pendulum_state_t x, double u, double dt);
double swingup_torque(furuta_pendulum_angle_reading_t r);
double catch_torque(furuta_pendulum_angle_reading_t r);
double stabilize_at_reference(furuta_pendulum_angle_reading_t r, double phi0);
double stabilize_torque(furuta_pendulum_angle_reading_t r);

#endif /* FURUTA_PHYSICS_H */
