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
"""Test suite for the Safari Client Onboarding application."""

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
