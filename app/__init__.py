# Copyright 2026 Safari Client Onboarding
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Safari Client Onboarding agent application package.

Re-exports `app` / `root_agent` from `app.safari_coordinator.agent` at the
package root, mirroring the new-hire-onboarding sample's `app/__init__.py`
(`from .agent import app`). This is what lets the ADK CLI discover the agent
graph when pointed at the `./app` directory directly (`adk eval ./app ...`,
`adk run ./app`, `adk web`), and it's the module the Makefile's `eval` /
`eval-idle` / `eval-direct` targets rely on.
"""

import os
import sys

if sys.platform == "darwin":
    _homebrew_paths = ["/opt/homebrew/lib", "/usr/local/lib"]
    _existing = os.environ.get("DYLD_FALLBACK_LIBRARY_PATH", "")
    _parts = _existing.split(":") if _existing else []
    for _p in _homebrew_paths:
        if os.path.isdir(_p) and _p not in _parts:
            _parts.append(_p)
    os.environ["DYLD_FALLBACK_LIBRARY_PATH"] = ":".join(_parts)

from app.safari_coordinator.agent import app, root_agent

__all__ = ["app", "root_agent"]
