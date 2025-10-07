# src/registry.py
# Domain → list of (code, module_path, run_func_name)
REGISTRY = {
    "jobs": [
        ("ORTOOLS", "optimiser.jobs.ortools", "run"),
        ("MILP",    "optimiser.jobs.milp",    "run"),
        ("SA",      "optimiser.jobs.sa",      "run"),
        ("GA",      "optimiser.jobs.ga",      "run"),
        ("TABU",    "optimiser.jobs.tabu",    "run"),
        ("VNS",     "optimiser.jobs.vns",     "run"),
    ],
    "route": [
        ("ROUTE_ORTOOLS", "optimiser.routes.ortools", "run"),
    ],
    "routes": [  # optional alias
        ("ROUTE_ORTOOLS", "optimiser.routes.ortools", "run"),
    ],
    "emissions": [],
}
