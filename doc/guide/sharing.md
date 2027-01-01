(sharing-configuration)=
# Sharing configuration

There is no profile registry: a shared configuration is just a function or global in a module you control, which each project imports.

```python
# in your shared module, e.g. mycompany_config.py
from dataclasses import replace

from pyprojkit import AnalysisConfig, ToolsConfig, create_recommended_tools


def create_mycompany_tools() -> ToolsConfig:
    return replace(create_recommended_tools(), analysis=AnalysisConfig())
```

```python
# in each project's pyprojconf.py
from mycompany_config import create_mycompany_tools

from pyprojkit import ProjectConfig, PythonVersions, RequiresPython

config = ProjectConfig(
    packages="my_package",
    requires_python=RequiresPython((3, 12)),
    pinned_python=PythonVersions(3, (12, 14)),
    tools=create_mycompany_tools(),
)
```

New formatters are equally pluggable: subclass `BaseFormatterConfig` (declaring the tool's `[tool.X]` table and command line) and include it in a `FormattingConfig` — the sync engine and format task pick it up automatically.
