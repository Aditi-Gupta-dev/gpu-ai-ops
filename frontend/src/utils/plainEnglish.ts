export interface MetricTooltipMeta {
  titleSimple: string;
  titleArchitect: string;
  whatItMeasures: string;
  normalVsDanger: string;
  analogy: string;
}

export const METRIC_TOOLTIPS: Record<string, MetricTooltipMeta> = {
  fleet_health: {
    titleSimple: 'Overall Data Center Health',
    titleArchitect: 'Composite Fleet Health Index (0–100)',
    whatItMeasures:
      'Combines chip errors, cooling headroom, and cluster launch pass rates across all 50 GPU servers.',
    normalVsDanger: 'Normal: 90–100 | Watch: 70–89 | Action Needed: below 70.',
    analogy:
      'Like a fitness tracker score for the whole supercomputer building.',
  },
  future_72h_risk: {
    titleSimple: '3-Day Warning Score',
    titleArchitect: '72-Hour Failure Probability (XGB+LGBM)',
    whatItMeasures:
      'Predicts the chance a GPU will break within the next 72 hours based on creeping error counters and factory batch history.',
    normalVsDanger: 'Normal: under 30% | Watch: 55%–80% | Urgent: over 80%.',
    analogy:
      'Like a weather radar warning you 3 days before a storm hits your neighborhood.',
  },
  xid_error: {
    titleSimple: 'Chip Error Code',
    titleArchitect: 'NVIDIA Xid Kernel Error Code',
    whatItMeasures:
      'Hardware alert codes sent directly by the GPU chip driver when memory, bridges, or motherboard links glitch.',
    normalVsDanger:
      'Normal: 0 (or harmless 63/94) | Danger: 48, 64, 74, 79, or 95.',
    analogy:
      'Like dashboard warning lights in a car: some just say "schedule an oil change" (63), while others mean "pull over now!" (79).',
  },
  hbm_remapped_rows: {
    titleSimple: 'Spare Memory Lanes Used',
    titleArchitect: 'HBM3 Remapped Memory Rows (0–512)',
    whatItMeasures:
      'Counts how many emergency backup memory lanes a GPU has used to replace worn-out cells.',
    normalVsDanger: 'Normal: under 64 | Ramping: 100–489 | Danger (Replace Chip): 490+.',
    analogy:
      'Like spare tires in a trunk — using a few is normal, but when 490 out of 512 spares are gone, the highway lane collapses.',
  },
  pcie_replay: {
    titleSimple: 'Motherboard Retry Storms',
    titleArchitect: 'PCIe Gen5 Replay Rate (/min)',
    whatItMeasures:
      'How many times per minute data had to be re-sent between the CPU motherboard and the GPU.',
    normalVsDanger: 'Normal: <= 8.0/min | Danger: > 8.0/min.',
    analogy:
      'Like having to repeat yourself 20 times on a crackly phone call.',
  },
  thermal_margin: {
    titleSimple: 'Overheat Safety Cushion',
    titleArchitect: 'DCGM 153 Thermal Margin (TLIMIT °C)',
    whatItMeasures:
      'How many degrees Celsius of cooling buffer remain before the GPU hits its emergency speed-brake temperature.',
    normalVsDanger: 'Normal: +5°C to +29°C | Danger: -2.0°C or lower.',
    analogy:
      'Like how much space is left before a pot of water boils over the rim.',
  },
  cdu_flow: {
    titleSimple: 'Water Cooling Pump Speed',
    titleArchitect: 'CDU Coolant Flow Rate (L/min) & Pressure (kPa)',
    whatItMeasures:
      'Measures how fast chilled liquid flows across the GPU cold-plates and whether pipe pressure is steady.',
    normalVsDanger:
      'Normal: ~2.5 L/min & 35 kPa | Real Leak/Clog: <1.9 L/min or <22 kPa | Sensor Glitch: 0.0 while chips stay cool.',
    analogy:
      'Like water pumping through a car radiator — if a hose leaks, pressure drops; if the gauge wire breaks, the needle drops to 0 while the engine stays cool.',
  },
  nccl_busbw: {
    titleSimple: 'GPU-to-GPU Teamwork Speed',
    titleArchitect: 'NCCL AllReduce BusBW (% of Gen Target)',
    whatItMeasures:
      'Tests how fast all GPUs share math answers with each other (450 Gbps target for H100/H200, 800 Gbps for GB200).',
    normalVsDanger: 'Normal: >= 92.0% of target | Fail: < 92.0%.',
    analogy:
      'Like a relay race where teammates must pass the baton at 92% of top speed or lose the race.',
  },
  ib_fabric: {
    titleSimple: 'Network Cable Health',
    titleArchitect: 'InfiniBand NDR Fabric Healthy Links (%)',
    whatItMeasures:
      'Percentage of 400 Gbps fiber-optic network lanes working at full speed without dropped signals.',
    normalVsDanger: 'Required: exactly 100.0% | Any drop (<100%) blocks cluster launch.',
    analogy:
      'Like inspecting every cable on a suspension bridge — 99% safe is NOT good enough to open traffic.',
  },
  sdc_errors: {
    titleSimple: 'Silent Math Mistakes',
    titleArchitect: '24h Burn-In Silent Data Corruption (SDC)',
    whatItMeasures:
      'Catches sneaky math errors during a 24-hour stress marathon where the chip gives a slightly wrong answer without crashing.',
    normalVsDanger: 'Required: 0 errors | Any >= 1 error requires chip replacement.',
    analogy:
      'Like a calculator that silently computes 1 + 1 = 1.999999 without showing an error screen.',
  },
  energy_kpi: {
    titleSimple: 'Electricity per Chip',
    titleArchitect: 'Energy Efficiency (kWh / GPU-hr) & Facility PUE',
    whatItMeasures:
      'How much total electricity (chips + cooling fans/pumps) each GPU uses in an hour.',
    normalVsDanger: 'Typical: 0.35 – 1.45 kWh/GPU-hr depending on workload & cooling.',
    analogy:
      'Like miles-per-gallon (MPG) for an AI supercomputer.',
  },
  noise_reduction: {
    titleSimple: 'Alert Noise Cut Down',
    titleArchitect: 'Deduplication & Correlation Noise Reduction (%)',
    whatItMeasures:
      'How many repeated or chained alerts Agent 4 merged into single clear repair incidents.',
    normalVsDanger: 'Higher is better: cuts alert floods so engineers fix root causes fast.',
    analogy:
      'Like bundling 10 ping notifications from the same smoke alarm into one clear alert.',
  },
  mtta_mttr: {
    titleSimple: 'Speed to Answer & Fix',
    titleArchitect: 'Mean Time to Acknowledge (MTTA) & Resolve (MTTR)',
    whatItMeasures:
      'Average minutes before an engineer picks up a ticket (MTTA) and closes the outage (MTTR).',
    normalVsDanger: 'P1 Critical SLA: Acknowledge <= 15 min.',
    analogy:
      'Like how fast paramedics answer the 911 call and how fast the patient recovers.',
  },
  billing_accuracy: {
    titleSimple: 'Bill Check Accuracy',
    titleArchitect: 'Deterministic Decimal Ground-Truth Match (%)',
    whatItMeasures:
      'How accurately Agent 5 reproduces verified expected invoice totals against benchmark records.',
    normalVsDanger: 'Target >= 95% exact cent match using Decimal arithmetic.',
    analogy:
      'Like double-checking every grocery receipt item against price tags before paying.',
  },
  revenue_leakage: {
    titleSimple: 'Unbilled Money Saved',
    titleArchitect: 'Potential Revenue Leakage (Underbilled)',
    whatItMeasures:
      'Total dollar value of real GPU usage or taxes accidentally left off draft customer bills.',
    normalVsDanger: 'Flagged for Finance review — never auto-charged without sign-off.',
    analogy:
      'Like noticing a cashier forgot to scan items in the cart before closing out.',
  },
  overbilling: {
    titleSimple: 'Customer Overcharges Caught',
    titleArchitect: 'Potential Customer Overbilling Detected',
    whatItMeasures:
      'Extra charges caused by duplicate metering, wrong hourly rates, or missing SLA/prepaid offsets.',
    normalVsDanger: 'Prevented from going out to preserve customer trust.',
    analogy:
      'Like catching when a store scanned your milk twice before handing you the bill.',
  },
};

export const XID_PLAIN_ENGLISH: Record<number, { simple: string; architect: string }> = {
  0: {
    simple: 'No chip errors (all clear)',
    architect: 'Xid 0 — Healthy',
  },
  48: {
    simple: 'Double-bit memory error (chip could not auto-fix a memory cell)',
    architect: 'Xid 48 — Double_Bit_ECC_Error',
  },
  63: {
    simple: 'Memory spare row reserved (safe — will clean up at next reboot)',
    architect: 'Xid 63 — Row_Remap_Recorded_NonFatal',
  },
  64: {
    simple: 'Spare memory lanes full (chip needs replacement)',
    architect: 'Xid 64 — Row_Remap_Failure_RMA',
  },
  74: {
    simple: 'High-speed GPU-to-GPU bridge link failed',
    architect: 'Xid 74 — NVLink_Error',
  },
  79: {
    simple: 'Graphics chip disconnected from motherboard (like unplugging a GPU mid-game)',
    architect: 'Xid 79 — GPU_Fallen_Off_Bus',
  },
  94: {
    simple: 'Contained memory error (caught cleanly by hardware)',
    architect: 'Xid 94 — Contained_ECC_Error',
  },
  95: {
    simple: 'Uncontained memory error (AI job stopped to prevent corrupted math)',
    architect: 'Xid 95 — Uncontained_ECC_Error',
  },
};

export const AGENT_FRIENDLY_META = {
  node_failure_watchdog: {
    simpleName: 'Health Watchdog',
    architectName: 'Agent 1 • Node Failure Predictor',
    shortDesc: 'Spots sick chips 72h early and books repairs without interrupting big AI jobs.',
    color: 'indigo',
  },
  power_thermal_guardian: {
    simpleName: 'Cooling & Power Guardian',
    architectName: 'Agent 2 • Power & Thermal (Read-Only)',
    shortDesc: 'Watches rack heat & water cooling, and tells broken sensors apart from real emergencies.',
    color: 'cyan',
  },
  test_orchestrator: {
    simpleName: 'Cluster Launchpad',
    architectName: 'Agent 3 • Bring-Up Test Orchestrator',
    shortDesc: 'Runs the 6-step pre-flight checklist and locks repeat-broken servers in quarantine.',
    color: 'emerald',
  },
  supervisor_correlator: {
    simpleName: 'AI Mission Boss',
    architectName: 'LangGraph Supervisor Correlator',
    shortDesc: 'Connects clues across all 4 operational agents so multi-layer incidents stay synced.',
    color: 'amber',
  },
  alert_triage_agent: {
    simpleName: 'Alert Triage & Remediation',
    architectName: 'Agent 4 • Alert Triage & 4-Benchmark Verification',
    shortDesc: 'Groups related alarms, removes duplicates, runs automated recovery + 4-benchmark checks, and opens repair tickets.',
    color: 'rose',
  },
} as const;

export interface GlossaryGuideItem {
  term: string;
  simpleName: string;
  category: 'Chip Health' | 'Cooling & Power' | 'Networking & Launch';
  analogy: string;
  plainExplanation: string;
  normalRange: string;
  dangerTrigger: string;
}

export const INTERACTIVE_GLOSSARY: GlossaryGuideItem[] = [
  {
    term: 'Xid 79 (GPU Fallen Off Bus)',
    simpleName: 'GPU Unplugged Itself',
    category: 'Chip Health',
    analogy: 'Like a gaming graphics card coming slightly loose from its motherboard slot mid-match.',
    plainExplanation: 'The main server computer suddenly loses all contact with the GPU over the PCIe data slot.',
    normalRange: 'Xid 0 (No error)',
    dangerTrigger: 'Immediate hardware cordon & triage',
  },
  {
    term: 'HBM3 Row Remapping',
    simpleName: 'Spare Memory Lanes',
    category: 'Chip Health',
    analogy: 'Like closing potholed highway lanes and shifting cars onto spare emergency lanes.',
    plainExplanation: 'GPUs keep 512 spare memory rows to bypass damaged spots. When 490+ are used up, the chip is worn out.',
    normalRange: '< 64 remapped rows',
    dangerTrigger: '>= 490 rows (or Xid 64) triggers RMA chip swap',
  },
  {
    term: 'PCIe Replay Rate',
    simpleName: 'Data Retry Storms',
    category: 'Chip Health',
    analogy: 'Like shouting "say that again!" over and over on a static-filled walkie-talkie.',
    plainExplanation: 'Measures how many corrupted packets per minute had to be resent between CPU and GPU.',
    normalRange: '<= 8.0 replays/min',
    dangerTrigger: '> 8.0 replays/min triggers DCGM alert',
  },
  {
    term: 'Lemon Manufacturing Batch',
    simpleName: 'Faulty Factory Batch',
    category: 'Chip Health',
    analogy: 'Like a car model recall where one week at the factory produced weak parts.',
    plainExplanation: 'Brand-new chips (<65 days old) from batch BATCH-2026-Q3-LEMON fail much earlier than mature chips.',
    normalRange: '90–620 days normal batch',
    dangerTrigger: '< 65 days & LEMON batch raises 72h risk',
  },
  {
    term: 'DCGM TLIMIT Margin',
    simpleName: 'Overheat Safety Cushion',
    category: 'Cooling & Power',
    analogy: 'Like the empty space at the top of a boiling kettle before water spills over.',
    plainExplanation: 'Shows how many degrees below its automatic slowdown limit the GPU is running.',
    normalRange: '> +2.0 °C headroom',
    dangerTrigger: '<= -2.0 °C triggers hardware slowdown',
  },
  {
    term: 'CDU Flow & Pressure Drop',
    simpleName: 'Liquid Cooling Pump & Pipes',
    category: 'Cooling & Power',
    analogy: 'Like blood pressure and pulse for the water loops cooling super-hot GB200 & H200 chips.',
    plainExplanation: 'Liquid Cooling Distribution Units push chilled water across cold-plates. Real leaks drop both flow and pressure while chips heat up.',
    normalRange: '~2.5 L/min & ~35 kPa',
    dangerTrigger: '< 1.9 L/min or < 22 kPa (if chips hot); 0.0 while chips cool = Sensor Fault!',
  },
  {
    term: 'Sensor Telemetry Fault',
    simpleName: 'Broken Thermometer Trick',
    category: 'Cooling & Power',
    analogy: 'Like a car thermometer claiming it is -12°C outside on a sunny summer day.',
    plainExplanation: 'A broken sensor reports 0 flow or -12°C inlet air while the GPU chips themselves stay cool and happy.',
    normalRange: 'Consistent sensor vs chip temp',
    dangerTrigger: 'Read-only calibration ticket (no panic shutdown!)',
  },
  {
    term: 'NCCL AllReduce BusBW',
    simpleName: 'GPU Teamwork Speed',
    category: 'Networking & Launch',
    analogy: 'Like 72 students in a group project passing notes — the whole class waits for the slowest lane.',
    plainExplanation: 'Measures real GPU-to-GPU communication speed against the chip generation target (450 Gbps H100/H200, 800 Gbps GB200).',
    normalRange: '>= 92.0% of generation target',
    dangerTrigger: '< 92.0% blocks cluster launch',
  },
  {
    term: 'InfiniBand NDR Fabric %',
    simpleName: 'Supercomputer Fiber Highway',
    category: 'Networking & Launch',
    analogy: 'Like checking every single cable on a suspension bridge before letting trucks cross.',
    plainExplanation: 'Even if overall NCCL speed hits 95%, a single degraded fiber link (<100%) can fail large AI training jobs.',
    normalRange: '100.0% healthy 400G links',
    dangerTrigger: '< 100.0% strictly fails Launchpad gate',
  },
  {
    term: 'Silent Data Corruption (SDC)',
    simpleName: 'Sneaky Math Glitch',
    category: 'Networking & Launch',
    analogy: 'Like a calculator that never crashes, yet silently answers 2 + 2 = 4.0001.',
    plainExplanation: 'Detected during the 24-hour burn-in stress test. Even 1 SDC error can ruin a multi-million-dollar AI training run.',
    normalRange: '0 SDC errors in 24h burn-in',
    dangerTrigger: '>= 1 SDC error blocks cluster & flags RMA',
  },
];
