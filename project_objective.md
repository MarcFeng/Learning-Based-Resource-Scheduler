# Introduction

Energy efficiency is a critical requirement in modern computing, particularly for embedded systems operating under strict power and thermal constraints. As processors handle increasingly demanding workloads, operating systems must minimize energy consumption without severely degrading performance. Linux addresses this through dynamic frequency scaling, adjusting processor clock speeds based on workload demand.

To manage this, Linux relies on CPU frequency governors [@linux_cpufreq], which follow predefined policies to react to changes in CPU activity. While effective for general use, static policies often fail to achieve an optimal trade-off between energy and speed across diverse workloads: running at a higher frequency finishes tasks faster at the cost of higher power draw, whereas lowering the frequency saves power but increases execution time.

This project investigates whether a reinforcement learning (RL) controller can outperform standard Linux frequency governors on a Raspberry Pi. By learning from live system measurements rather than relying solely on fixed rules, the controller aims to select CPU frequencies that reduce total energy consumption while maintaining acceptable execution performance.

## Problem Statement

Achieving optimal energy efficiency on embedded Linux devices presents three core challenges:

1. **Limitations of Static Policies:** Standard Linux governors [@linux_cpufreq] apply uniform heuristics that do not adapt to the specific computational characteristics of varying workloads, leading to wasted energy or unnecessary execution delays.
2. **Lack of Direct Power Visibility:** Software metrics such as CPU utilization do not directly reflect electrical power draw, requiring external hardware telemetry to evaluate true energy consumption.
3. **Hardware Safety Boundaries:** Any dynamic controller must operate strictly within the supported frequency states of the Raspberry Pi without triggering thermal instability or violating hardware protection limits.

Our project addresses whether an RL controller—guided by real-time electrical power and system performance measurements—can make more efficient frequency decisions than built-in Linux governors under realistic workloads.

## Background or Related Work

## Objectives

The primary goal of this project is to design, implement, and benchmark an RL-based CPU frequency controller on a Raspberry Pi running Linux. Specifically, we aim to:

- **Establish System Control:** Configure the Raspberry Pi environment, identify supported CPU frequencies and governors, and verify safe programmatic frequency switching.
- **Build a Hardware-Software Telemetry Pipeline:** Integrate an INA219 current/voltage sensor [@ti_ina219] with Linux system monitors to log electrical power, CPU utilization, core temperature, and task execution time.
- **Develop an RL Frequency Controller:** Adapt an existing reinforcement learning framework to observe live system states and select appropriate CPU frequencies that balance energy savings against execution delay and thermal limits.
- **Benchmark Against Baseline Governors:** Evaluate the RL controller against standard Linux governors across repeated workloads using total energy consumption, execution time, energy-delay product (EDP), operating temperature, and controller runtime overhead.

## Our Approach

Our methodology proceeds in four stages:

First, we will configure the Raspberry Pi and establish baseline performance profiles by running representative workloads under existing Linux frequency governors while logging power, utilization, temperature, and execution time.

Next, we will adapt an RL framework in which the agent observes system telemetry and selects from the Pi's supported CPU frequencies. The reward function will incentivize lower energy consumption while penalizing excessive execution delays and elevated temperatures. Before hardware deployment, we will validate the agent's behavior in simulation using collected system traces.

During live hardware testing, the controller will periodically sample system state, apply a frequency action, and record outcomes. Built-in hardware thermal protections will remain active at all times, and a failsafe mechanism will automatically revert control to a standard Linux governor if sensor reads or frequency updates fail.

Finally, we will run repeated trials across identical workloads to compare the RL controller against baseline governors, assessing consistency and determining whether the energy-efficiency gains justify the controller's computational overhead.
