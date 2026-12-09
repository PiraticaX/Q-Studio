---
slug: experiment-registry
title: Experiment registry
category: product
summary: Every run belongs to an experiment; the registry groups runs, shows their aggregate status and lets you compare them.
tags: experiments, registry
aliases: experiments, experiment registry
keywords: experiment, registry, runs
related: comparing-runs, reproducibility-metadata
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
Each job (run) is attached to an **experiment**. When you submit without choosing one, Q-Studio creates an experiment named after the run.

The registry shows, per experiment, the number of runs, the latest run time and an aggregate status: an active run is shown while one exists; otherwise failures, time-outs and unknown outcomes take precedence over successes.

Select two to six runs and choose **Compare** to open the comparison report (see *Comparing runs*).
