// Jest setup provided by Grafana scaffolding
import './.config/jest-setup';

// The scaffold's MessageChannel comes from Node and keeps Jest from exiting. React uses timers without it.
delete global.MessageChannel;
