"""Single source of truth for N0ctOS setup capabilities.

Environment profiles are presentation groups; environment options are the
individually selectable, system-scoped components persisted in system.json.
All mutations are delegated to reviewed N0ctOS n0ct-patch YAML files.
"""
from copy import deepcopy


def _patches(path: str) -> dict:
    return {
        "add": [f"environments/{path}.add.yaml"],
        "remove": [f"environments/{path}.remove.yaml"],
    }


def _session_option(
    label: str,
    description: str,
    patch_path: str,
    *,
    service_unit: str | None = None,
) -> dict:
    option = {
        "label": label,
        "description": description,
        "requires": [],
        "conflicts": [],
        "patches": {
            "add": [f"sessions/{patch_path}.add.yaml"],
            "remove": [f"sessions/{patch_path}.remove.yaml"],
        },
    }
    if service_unit:
        option["service_unit"] = service_unit
    return option


_SESSION_DOMAINS = {
    "window_managers": {
        "scope": "system",
        "selection": "multiple",
        "advanced": False,
        "label": "Window managers",
        "description": "Install or remove supported window managers and Wayland compositors.",
        "options": {
            "hyprland": _session_option(
                "Hyprland",
                "Dynamic tiling Wayland compositor.",
                "window-managers/hyprland",
                
            ),
        },
    },
    "desktop_environments": {
        "scope": "system",
        "selection": "multiple",
        "advanced": False,
        "label": "Desktop environments",
        "description": "Install or remove complete desktop environments.",
        "options": {
            "gnome": _session_option(
                "GNOME",
                "The GNOME Shell desktop, settings tools and file manager. GDM remains a separate greeter choice.",
                "desktop-environments/gnome",
                
            ),
            "cosmic": _session_option(
                "COSMIC",
                "The COSMIC desktop session, compositor, panel, settings and core desktop applications. The active login manager is selected separately.",
                "desktop-environments/cosmic",
                
            ),
        },
    },
    "greeters": {
        "scope": "system",
        "selection": "multiple",
        "advanced": False,
        "label": "Login greeters",
        "description": "Install or remove login managers. Multiple greeters may be installed, with one configured as the default.",
        "options": {
            "sddm": _session_option(
                "SDDM",
                "Qt-based display manager for X11 and Wayland sessions.",
                "greeters/sddm",
                service_unit="sddm.service",
                
            ),
            "gdm": _session_option(
                "GDM",
                "GNOME Display Manager.",
                "greeters/gdm",
                service_unit="gdm.service",
                
            ),
            "greetd": _session_option(
                "greetd + tuigreet",
                "Lightweight greetd login service with the tuigreet console frontend.",
                "greeters/greetd",
                service_unit="greetd.service",
                
            ),
        },
    },
}


def _component(
    identifier: str,
    label: str,
    description: str,
    profile: str,
    group: str,
    *,
    shared_id: str | None = None,
    requires: list[str] | None = None,
    conflicts: list[str] | None = None,
    recommended: bool = False,
    upstream_url: str | None = None,
    patch_path: str | None = None,
    warning: str | None = None,
) -> dict:
    category, profile_id = profile.split(".", 1)
    return {
        "label": label,
        "description": description,
        "profile": profile,
        "category": category,
        "group": group,
        "shared_id": shared_id,
        "requires": requires or [],
        "conflicts": conflicts or [],
        "recommended": recommended,
        "upstream_url": upstream_url or "",
        "warning": warning or "",
        "patches": _patches(patch_path or f"{category}/{profile_id}/{identifier}"),
    }


def _profile(
    identifier: str,
    category: str,
    label: str,
    description: str,
    groups: list[dict],
    system_changes: list[str] | None = None,
    settings: list[dict] | None = None,
) -> dict:
    return {
        "id": identifier,
        "category": category,
        "label": label,
        "description": description,
        "system_changes": system_changes or [],
        "groups": groups,
        "settings": settings or [],
    }


def _group(identifier: str, label: str, *components: str) -> dict:
    return {"id": identifier, "label": label, "components": list(components)}


# Shared editor components use the same resource ID and patch files in every
# language profile. The UI shows them as owned by the profile that selected
# them, and the resolver retains them until their last owner is removed.
_SHARED_VSCODE = "development-vscode"
_SHARED_ZED = "development-zed"
_SHARED_CODE_OSS = "development-code-oss"

_ENVIRONMENT_COMPONENTS = {
    # ------------------------------------------------------------------
    # Gaming
    # ------------------------------------------------------------------
    "gaming-steam": _component(
        "gaming-steam",
        "Steam",
        "Steam client and its native Linux integration.",
        "gaming.core",
        "platforms",
        recommended=True,
        warning="The multilib repository must be enabled for Steam's 32-bit runtime dependencies.",
        
    ),
    "gaming-lutris": _component(
        "gaming-lutris",
        "Lutris",
        "Open-source game launcher and library manager.",
        "gaming.core",
        "platforms",
        
    ),
    "gaming-heroic": _component(
        "gaming-heroic",
        "Heroic Games Launcher",
        "Launcher for supported Epic, GOG and Amazon libraries.",
        "gaming.core",
        "platforms",
        upstream_url="https://heroicgameslauncher.com/",
        
    ),
    "gaming-bottles": _component(
        "gaming-bottles",
        "Bottles",
        "Manage isolated Wine environments for Windows applications and games.",
        "gaming.core",
        "platforms",
        upstream_url="https://usebottles.com/",
        
    ),
    "gaming-wine": _component(
        "gaming-wine",
        "Wine",
        "Windows compatibility layer for Linux.",
        "gaming.core",
        "compatibility",
        conflicts=["environments.gaming-wine-staging"],
        
    ),
    "gaming-wine-staging": _component(
        "gaming-wine-staging",
        "Wine Staging",
        "Experimental Wine patches for compatibility testing.",
        "gaming.core",
        "compatibility",
        conflicts=["environments.gaming-wine"],
        
    ),
    "gaming-winetricks": _component(
        "gaming-winetricks",
        "Winetricks",
        "Manage common runtime libraries and settings in Wine prefixes.",
        "gaming.core",
        "compatibility",
        requires=["environments.gaming-wine"],
        
    ),
    "gaming-proton-ge": _component(
        "gaming-proton-ge",
        "Proton-GE",
        "Community Proton build for additional game compatibility.",
        "gaming.core",
        "compatibility",
        upstream_url="https://github.com/GloriousEggroll/proton-ge-custom",
        
    ),
    "gaming-gamescope": _component(
        "gaming-gamescope",
        "Gamescope",
        "Micro-compositor for game scaling, frame pacing and nested sessions.",
        "gaming.core",
        "performance",
        
    ),
    "gaming-gamemode": _component(
        "gaming-gamemode",
        "GameMode",
        "Per-game performance tuning service.",
        "gaming.core",
        "performance",
        
    ),
    "gaming-mangohud": _component(
        "gaming-mangohud",
        "MangoHud",
        "In-game performance and hardware monitoring overlay.",
        "gaming.core",
        "performance",
        
    ),
    "gaming-goverlay": _component(
        "gaming-goverlay",
        "GOverlay",
        "Graphical configuration utility for MangoHud and related overlays.",
        "gaming.core",
        "performance",
        
    ),
    "gaming-vkbasalt": _component(
        "gaming-vkbasalt",
        "vkBasalt",
        "Vulkan post-processing layer for supported games.",
        "gaming.core",
        "performance",
        
    ),
    "gaming-obs": _component(
        "gaming-obs",
        "OBS Studio",
        "Recording and live-streaming studio.",
        "gaming.core",
        "capture",
        
    ),
    "gaming-discord": _component(
        "gaming-discord",
        "Discord",
        "Voice, text and community communication client.",
        "gaming.core",
        "capture",
        
    ),
    "gaming-steam-devices": _component(
        "gaming-steam-devices",
        "Controller rules",
        "Additional udev rules for supported game controllers.",
        "gaming.core",
        "controllers",
        
    ),

    # ------------------------------------------------------------------
    # Minecraft — vendor launcher plus independently selectable extras.
    # ------------------------------------------------------------------
    "minecraft-launcher": _component(
        "minecraft-launcher",
        "Official Minecraft Launcher",
        "The original Mojang/Microsoft launcher, packaged by the community from the vendor's official distribution.",
        "gaming.minecraft",
        "launcher",
        recommended=True,
        upstream_url="https://www.minecraft.net/en-us/download",
        warning="Requires a valid Minecraft account and acceptance of the vendor terms.",
        
    ),
    "minecraft-java-8": _component(
        "minecraft-java-8",
        "Java 8 runtime",
        "Legacy Java runtime for older modpacks and versions.",
        "gaming.minecraft",
        "java",
        
    ),
    "minecraft-java-17": _component(
        "minecraft-java-17",
        "Java 17 runtime",
        "Java runtime used by many older modern-era modpacks.",
        "gaming.minecraft",
        "java",
        
    ),
    "minecraft-java-21": _component(
        "minecraft-java-21",
        "Java 21 runtime",
        "Current long-term-support runtime for modern Minecraft releases.",
        "gaming.minecraft",
        "java",
        recommended=True,
        
    ),
    "minecraft-fabric": _component(
        "minecraft-fabric",
        "Fabric",
        "Official Fabric installer JAR, downloaded from Fabric's official metadata and Maven endpoints.",
        "gaming.minecraft",
        "mod-loaders",
        upstream_url="https://fabricmc.net/",
        
    ),
    "minecraft-forge": _component(
        "minecraft-forge",
        "Minecraft Forge",
        "Official Forge installer JAR, downloaded from Forge's official Maven metadata.",
        "gaming.minecraft",
        "mod-loaders",
        upstream_url="https://files.minecraftforge.net/",
        
    ),
    "minecraft-neoforge": _component(
        "minecraft-neoforge",
        "NeoForge",
        "Official NeoForge installer JAR, downloaded from NeoForged's Maven repository.",
        "gaming.minecraft",
        "mod-loaders",
        upstream_url="https://neoforged.net/",
        
    ),
    "minecraft-quilt": _component(
        "minecraft-quilt",
        "Quilt",
        "Official Quilt installer JAR, downloaded from the QuiltMC release feed.",
        "gaming.minecraft",
        "mod-loaders",
        upstream_url="https://quiltmc.org/",
        
    ),
    "minecraft-server": _component(
        "minecraft-server",
        "Official Java server",
        "Latest official Minecraft Java server JAR, downloaded from Mojang's version manifest.",
        "gaming.minecraft",
        "server",
        upstream_url="https://www.minecraft.net/en-us/download/server",
        
    ),

    # ------------------------------------------------------------------
    # Development — shared foundation and language-specific toolchains.
    # ------------------------------------------------------------------
    "development-git": _component(
        "development-git",
        "Git",
        "Distributed version control.",
        "development.core",
        "foundation",
        recommended=True,
        
    ),
    "development-github-cli": _component(
        "development-github-cli",
        "GitHub CLI",
        "Manage GitHub repositories, issues and pull requests from the terminal.",
        "development.core",
        "foundation",
        
    ),
    "development-cmake": _component(
        "development-cmake",
        "CMake",
        "Cross-platform build-system generator.",
        "development.core",
        "foundation",
        shared_id="development-cmake",
        
    ),
    "development-ninja": _component(
        "development-ninja",
        "Ninja",
        "Fast build system commonly paired with CMake.",
        "development.core",
        "foundation",
        shared_id="development-ninja",
        
    ),
    "development-vscode": _component(
        "development-vscode",
        "Visual Studio Code",
        "Microsoft-branded VS Code binary; community-packaged for Arch.",
        "development.core",
        "editors",
        shared_id=_SHARED_VSCODE,
        recommended=True,
        patch_path="development/shared/visual-studio-code",
        upstream_url="https://code.visualstudio.com/",
        
    ),
    "development-code-oss": _component(
        "development-code-oss",
        "Code - OSS",
        "Arch Linux's open-source build of Visual Studio Code.",
        "development.core",
        "editors",
        shared_id=_SHARED_CODE_OSS,
        upstream_url="https://github.com/microsoft/vscode",
        
    ),
    "development-zed": _component(
        "development-zed",
        "Zed",
        "Fast native code editor.",
        "development.core",
        "editors",
        shared_id=_SHARED_ZED,
        patch_path="development/shared/zed",
        upstream_url="https://zed.dev/",
        
    ),
    "development-jetbrains-toolbox": _component(
        "development-jetbrains-toolbox",
        "JetBrains Toolbox",
        "Manage JetBrains IDE installations and updates.",
        "development.core",
        "editors",
        upstream_url="https://www.jetbrains.com/toolbox-app/",
        
    ),

    # Rust
    "development-rustup": _component(
        "development-rustup",
        "Rustup + Cargo",
        "Rust toolchain installer, compiler and Cargo package manager.",
        "development.rust",
        "toolchain",
        recommended=True,
        upstream_url="https://rust-lang.org/tools/install/",
        
    ),
    "development-rust-analyzer": _component(
        "development-rust-analyzer",
        "rust-analyzer",
        "Language server for Rust editor integrations.",
        "development.rust",
        "toolchain",
        
    ),
    "development-rust-debuggers": _component(
        "development-rust-debuggers",
        "Debugging tools",
        "GDB and LLDB support for native Rust debugging.",
        "development.rust",
        "toolchain",
        shared_id="development-native-debuggers",
        
    ),
    "development-rust-vscode": _component(
        "development-rust-vscode",
        "Visual Studio Code",
        "VS Code with Rust Analyzer and debugging integration.",
        "development.rust",
        "editors",
        shared_id=_SHARED_VSCODE,
        recommended=True,
        patch_path="development/shared/visual-studio-code",
        upstream_url="https://code.visualstudio.com/",
        
    ),
    "development-rust-zed": _component(
        "development-rust-zed",
        "Zed",
        "Zed editor with Rust language support.",
        "development.rust",
        "editors",
        shared_id=_SHARED_ZED,
        patch_path="development/shared/zed",
        upstream_url="https://zed.dev/",
        
    ),
    "development-rust-rustrover": _component(
        "development-rust-rustrover",
        "RustRover",
        "JetBrains IDE dedicated to Rust development.",
        "development.rust",
        "editors",
        recommended=True,
        upstream_url="https://www.jetbrains.com/rust/",
        
    ),

    # Go
    "development-go": _component(
        "development-go",
        "Go toolchain",
        "Go compiler, standard library and go command.",
        "development.go",
        "toolchain",
        recommended=True,
        upstream_url="https://go.dev/dl/",
        
    ),
    "development-gopls": _component(
        "development-gopls",
        "gopls",
        "Official Go language server.",
        "development.go",
        "toolchain",
        upstream_url="https://pkg.go.dev/golang.org/x/tools/gopls",
        
    ),
    "development-delve": _component(
        "development-delve",
        "Delve debugger",
        "Debugger for Go programs.",
        "development.go",
        "toolchain",
        
    ),
    "development-golangci-lint": _component(
        "development-golangci-lint",
        "golangci-lint",
        "Aggregated Go linters and static analysis.",
        "development.go",
        "toolchain",
        
    ),
    "development-go-vscode": _component(
        "development-go-vscode",
        "Visual Studio Code",
        "VS Code with the Go extension and gopls integration.",
        "development.go",
        "editors",
        shared_id=_SHARED_VSCODE,
        recommended=True,
        patch_path="development/shared/visual-studio-code",
        upstream_url="https://code.visualstudio.com/",
        
    ),
    "development-go-zed": _component(
        "development-go-zed",
        "Zed",
        "Zed editor with Go language support.",
        "development.go",
        "editors",
        shared_id=_SHARED_ZED,
        patch_path="development/shared/zed",
        upstream_url="https://zed.dev/",
        
    ),
    "development-goland": _component(
        "development-goland",
        "GoLand",
        "JetBrains IDE for Go development.",
        "development.go",
        "editors",
        recommended=True,
        upstream_url="https://www.jetbrains.com/go/",
        
    ),

    # JavaScript / TypeScript
    "development-nodejs": _component(
        "development-nodejs",
        "Node.js",
        "JavaScript runtime and npm package manager.",
        "development.javascript-typescript",
        "runtimes",
        recommended=True,
        upstream_url="https://nodejs.org/",
        
    ),
    "development-pnpm": _component(
        "development-pnpm",
        "pnpm",
        "Disk-efficient Node.js package manager.",
        "development.javascript-typescript",
        "package-managers",
        
    ),
    "development-yarn": _component(
        "development-yarn",
        "Yarn",
        "Alternative JavaScript package manager.",
        "development.javascript-typescript",
        "package-managers",
        
    ),
    "development-bun": _component(
        "development-bun",
        "Bun",
        "JavaScript runtime, bundler, test runner and package manager.",
        "development.javascript-typescript",
        "runtimes",
        upstream_url="https://bun.sh/",
        
    ),
    "development-deno": _component(
        "development-deno",
        "Deno",
        "JavaScript and TypeScript runtime with built-in tooling.",
        "development.javascript-typescript",
        "runtimes",
        upstream_url="https://deno.com/",
        
    ),
    "development-typescript": _component(
        "development-typescript",
        "TypeScript",
        "Typed JavaScript compiler and language tooling.",
        "development.javascript-typescript",
        "tooling",
        
    ),
    "development-javascript-vscode": _component(
        "development-javascript-vscode",
        "Visual Studio Code",
        "VS Code with JavaScript and TypeScript support.",
        "development.javascript-typescript",
        "editors",
        shared_id=_SHARED_VSCODE,
        recommended=True,
        patch_path="development/shared/visual-studio-code",
        upstream_url="https://code.visualstudio.com/",
        
    ),
    "development-javascript-zed": _component(
        "development-javascript-zed",
        "Zed",
        "Zed editor with JavaScript and TypeScript support.",
        "development.javascript-typescript",
        "editors",
        shared_id=_SHARED_ZED,
        patch_path="development/shared/zed",
        upstream_url="https://zed.dev/",
        
    ),
    "development-webstorm": _component(
        "development-webstorm",
        "WebStorm",
        "JetBrains IDE for JavaScript and TypeScript.",
        "development.javascript-typescript",
        "editors",
        recommended=True,
        upstream_url="https://www.jetbrains.com/webstorm/",
        
    ),

    # Python
    "development-python": _component(
        "development-python",
        "Python",
        "Python interpreter and standard library.",
        "development.python",
        "runtime",
        recommended=True,
        upstream_url="https://www.python.org/",
        
    ),
    "development-python-pip": _component(
        "development-python-pip",
        "pip",
        "Python package installer.",
        "development.python",
        "tooling",
        
    ),
    "development-uv": _component(
        "development-uv",
        "uv",
        "Fast Python package and project manager.",
        "development.python",
        "tooling",
        upstream_url="https://docs.astral.sh/uv/",
        
    ),
    "development-pipx": _component(
        "development-pipx",
        "pipx",
        "Install Python CLI applications in isolated environments.",
        "development.python",
        "tooling",
        
    ),
    "development-poetry": _component(
        "development-poetry",
        "Poetry",
        "Python dependency and project management.",
        "development.python",
        "tooling",
        
    ),
    "development-jupyter": _component(
        "development-jupyter",
        "JupyterLab",
        "Interactive notebooks and data-science workbench.",
        "development.python",
        "tooling",
        
    ),
    "development-python-lint": _component(
        "development-python-lint",
        "Ruff + mypy",
        "Python linting, formatting and static type checking.",
        "development.python",
        "tooling",
        
    ),
    "development-python-vscode": _component(
        "development-python-vscode",
        "Visual Studio Code",
        "VS Code with Python and debugging support.",
        "development.python",
        "editors",
        shared_id=_SHARED_VSCODE,
        recommended=True,
        patch_path="development/shared/visual-studio-code",
        upstream_url="https://code.visualstudio.com/",
        
    ),
    "development-python-zed": _component(
        "development-python-zed",
        "Zed",
        "Zed editor with Python support.",
        "development.python",
        "editors",
        shared_id=_SHARED_ZED,
        patch_path="development/shared/zed",
        upstream_url="https://zed.dev/",
        
    ),
    "development-pycharm": _component(
        "development-pycharm",
        "PyCharm",
        "JetBrains IDE for Python development.",
        "development.python",
        "editors",
        recommended=True,
        upstream_url="https://www.jetbrains.com/pycharm/",
        
    ),

    # C / C++
    "development-gcc": _component(
        "development-gcc",
        "GCC",
        "GNU C and C++ compiler toolchain.",
        "development.cpp",
        "compilers",
        recommended=True,
        
    ),
    "development-clang": _component(
        "development-clang",
        "Clang / LLVM",
        "LLVM C, C++ and Objective-C compiler toolchain.",
        "development.cpp",
        "compilers",
        
    ),
    "development-cpp-cmake": _component(
        "development-cpp-cmake",
        "CMake",
        "Cross-platform build-system generator shared with Development Core.",
        "development.cpp",
        "build",
        shared_id="development-cmake",
        patch_path="development/core/development-cmake",
        
    ),
    "development-cpp-ninja": _component(
        "development-cpp-ninja",
        "Ninja",
        "Fast build system shared with Development Core.",
        "development.cpp",
        "build",
        shared_id="development-ninja",
        patch_path="development/core/development-ninja",
        
    ),
    "development-cpp-debug": _component(
        "development-cpp-debug",
        "Debuggers",
        "GDB and LLDB native debuggers.",
        "development.cpp",
        "debugging",
        shared_id="development-native-debuggers",
        patch_path="development/rust/development-rust-debuggers",
        
    ),
    "development-cpp-vscode": _component(
        "development-cpp-vscode",
        "Visual Studio Code",
        "VS Code with C/C++ and CMake integration.",
        "development.cpp",
        "editors",
        shared_id=_SHARED_VSCODE,
        recommended=True,
        patch_path="development/shared/visual-studio-code",
        upstream_url="https://code.visualstudio.com/",
        
    ),
    "development-cpp-zed": _component(
        "development-cpp-zed",
        "Zed",
        "Zed editor with C and C++ support.",
        "development.cpp",
        "editors",
        shared_id=_SHARED_ZED,
        patch_path="development/shared/zed",
        upstream_url="https://zed.dev/",
        
    ),
    "development-clion": _component(
        "development-clion",
        "CLion",
        "JetBrains C and C++ IDE.",
        "development.cpp",
        "editors",
        recommended=True,
        upstream_url="https://www.jetbrains.com/clion/",
        
    ),

    # Java
    "development-jdk-17": _component(
        "development-jdk-17",
        "OpenJDK 17",
        "Java 17 development kit.",
        "development.java",
        "toolchain",
        
    ),
    "development-jdk-21": _component(
        "development-jdk-21",
        "OpenJDK 21",
        "Java 21 development kit.",
        "development.java",
        "toolchain",
        recommended=True,
        
    ),
    "development-gradle": _component(
        "development-gradle",
        "Gradle",
        "Build automation system for JVM projects.",
        "development.java",
        "build",
        
    ),
    "development-maven": _component(
        "development-maven",
        "Maven",
        "Build and dependency management for JVM projects.",
        "development.java",
        "build",
        
    ),
    "development-java-vscode": _component(
        "development-java-vscode",
        "Visual Studio Code",
        "VS Code with Java language and debugging support.",
        "development.java",
        "editors",
        shared_id=_SHARED_VSCODE,
        recommended=True,
        patch_path="development/shared/visual-studio-code",
        upstream_url="https://code.visualstudio.com/",
        
    ),
    "development-java-zed": _component(
        "development-java-zed",
        "Zed",
        "Zed editor with Java support.",
        "development.java",
        "editors",
        shared_id=_SHARED_ZED,
        patch_path="development/shared/zed",
        upstream_url="https://zed.dev/",
        
    ),
    "development-intellij": _component(
        "development-intellij",
        "IntelliJ IDEA",
        "JetBrains IDE for Java and Kotlin development.",
        "development.java",
        "editors",
        recommended=True,
        upstream_url="https://www.jetbrains.com/idea/",
        
    ),

    # .NET
    "development-dotnet-sdk": _component(
        "development-dotnet-sdk",
        ".NET SDK",
        "SDK for building and compiling .NET applications.",
        "development.dotnet",
        "toolchain",
        recommended=True,
        upstream_url="https://dotnet.microsoft.com/",
        
    ),
    "development-dotnet-runtime": _component(
        "development-dotnet-runtime",
        ".NET runtime",
        "Runtime for executing .NET applications.",
        "development.dotnet",
        "toolchain",
        
    ),
    "development-aspnet-runtime": _component(
        "development-aspnet-runtime",
        "ASP.NET Core runtime",
        "Runtime for ASP.NET Core applications.",
        "development.dotnet",
        "toolchain",
        
    ),
    "development-dotnet-vscode": _component(
        "development-dotnet-vscode",
        "Visual Studio Code",
        "VS Code with C# and .NET tooling.",
        "development.dotnet",
        "editors",
        shared_id=_SHARED_VSCODE,
        recommended=True,
        patch_path="development/shared/visual-studio-code",
        upstream_url="https://code.visualstudio.com/",
        
    ),
    "development-dotnet-zed": _component(
        "development-dotnet-zed",
        "Zed",
        "Zed editor for .NET source files.",
        "development.dotnet",
        "editors",
        shared_id=_SHARED_ZED,
        patch_path="development/shared/zed",
        upstream_url="https://zed.dev/",
        
    ),
    "development-rider": _component(
        "development-rider",
        "Rider",
        "JetBrains cross-platform .NET IDE.",
        "development.dotnet",
        "editors",
        recommended=True,
        upstream_url="https://www.jetbrains.com/rider/",
        
    ),
}


_ENVIRONMENT_PROFILES = [
    _profile(
        "gaming.core", "gaming", "Core",
        "Optional game platforms, Windows compatibility, performance, capture and controller tools.",
        [
            _group("platforms", "Game platforms", "gaming-steam", "gaming-lutris", "gaming-heroic", "gaming-bottles"),
            _group("compatibility", "Compatibility", "gaming-wine", "gaming-wine-staging", "gaming-winetricks", "gaming-proton-ge"),
            _group("performance", "Performance and overlays", "gaming-gamescope", "gaming-gamemode", "gaming-mangohud", "gaming-goverlay", "gaming-vkbasalt"),
            _group("capture", "Capture and communication", "gaming-obs", "gaming-discord"),
            _group("controllers", "Controllers", "gaming-steam-devices"),
        ],
        [
            "Adds only the game platforms and compatibility tools selected above.",
            "Performance tools remain opt-in; no global CPU governor or kernel tuning is enabled automatically.",
            "Controller udev rules are installed only when selected.",
        ],
        [
            {
                "id": "steam-play-all",
                "label": "Enable Steam Play for all titles",
                "type": "boolean",
                "default": False,
                "description": "Stores the requested Steam compatibility preference; it is applied only when Steam is selected.",
            },
            {
                "id": "mangohud-default",
                "label": "Use MangoHud by default",
                "type": "boolean",
                "default": False,
                "description": "Keeps the overlay opt-in per game unless enabled here.",
            },
        ],
    ),
    _profile(
        "gaming.minecraft", "gaming", "Minecraft",
        "The official Minecraft Launcher, Java runtimes, official server software and optional mod loaders.",
        [
            _group("launcher", "Launcher", "minecraft-launcher"),
            _group("java", "Java runtimes", "minecraft-java-8", "minecraft-java-17", "minecraft-java-21"),
            _group("mod-loaders", "Mod loaders", "minecraft-fabric", "minecraft-forge", "minecraft-neoforge", "minecraft-quilt"),
            _group("server", "Server software", "minecraft-server"),
        ],
        [
            "The launcher is downloaded from Minecraft's official distribution page.",
            "Java runtimes and mod loaders are independent optional selections.",
            "No third-party Minecraft launcher is bundled.",
        ],
        [
            {
                "id": "preferred-java",
                "label": "Preferred Java runtime",
                "type": "choice",
                "default": "21",
                "options": [
                    {"id": "8", "label": "Java 8"},
                    {"id": "17", "label": "Java 17"},
                    {"id": "21", "label": "Java 21"},
                ],
                "description": "Preference only; select the corresponding runtime above to install it.",
            },
        ],
    ),
    _profile(
        "development.core", "development", "Core",
        "Shared source-control, build utilities and editor choices. Language runtimes remain separate.",
        [
            _group("foundation", "Foundation", "development-git", "development-github-cli", "development-cmake", "development-ninja"),
            _group("editors", "Shared editors", "development-vscode", "development-code-oss", "development-zed", "development-jetbrains-toolbox"),
        ],
        [
            "Provides shared development tools used by multiple language profiles.",
            "Editor components are shared across language cards and are not installed more than once.",
        ],
        [
            {
                "id": "git-default-branch",
                "label": "Default Git branch name",
                "type": "choice",
                "default": "main",
                "options": [{"id": "main", "label": "main"}, {"id": "master", "label": "master"}],
                "description": "Stored as a system preference for future Git profile integration; it does not rewrite existing repositories.",
            },
        ],
    ),
    _profile(
        "development.rust", "development", "Rust",
        "Rust toolchain, Cargo, language-server, debugger and editor options.",
        [
            _group("toolchain", "Toolchain and tooling", "development-rustup", "development-rust-analyzer", "development-rust-debuggers"),
            _group("editors", "Editors and IDEs", "development-rust-vscode", "development-rust-zed", "development-rust-rustrover"),
        ],
        [
            "Rustup manages the selected Rust toolchain and installs Cargo with rustc.",
            "Rust Analyzer and debugger integrations are independent optional components.",
        ],
        [
            {
                "id": "channel",
                "label": "Default Rust channel",
                "type": "choice",
                "default": "stable",
                "options": [{"id": "stable", "label": "Stable"}, {"id": "beta", "label": "Beta"}, {"id": "nightly", "label": "Nightly"}],
                "description": "Desired default channel; it does not install a toolchain unless Rustup is selected.",
            },
            {
                "id": "install-docs",
                "label": "Install Rust documentation",
                "type": "boolean",
                "default": False,
                "description": "Include local standard-library and toolchain documentation when the patch mapping supports it.",
            },
        ],
    ),
    _profile(
        "development.go", "development", "Go",
        "Go runtime, language server, debugger, linter and editor options.",
        [
            _group("toolchain", "Toolchain and tooling", "development-go", "development-gopls", "development-delve", "development-golangci-lint"),
            _group("editors", "Editors and IDEs", "development-go-vscode", "development-go-zed", "development-goland"),
        ],
        [
            "Installs the Go toolchain only when selected.",
            "gopls, Delve and golangci-lint remain independently optional.",
        ],
        [
            {
                "id": "gopath-mode",
                "label": "Go workspace preference",
                "type": "choice",
                "default": "default",
                "options": [{"id": "default", "label": "Go default"}, {"id": "workspace", "label": "Workspace-oriented"}],
                "description": "Saved as desired configuration; no existing source tree is moved.",
            },
        ],
    ),
    _profile(
        "development.javascript-typescript", "development", "JavaScript / TypeScript",
        "Node.js, alternative runtimes, package managers, TypeScript and editors.",
        [
            _group("runtimes", "Runtimes", "development-nodejs", "development-bun", "development-deno"),
            _group("package-managers", "Package managers", "development-pnpm", "development-yarn"),
            _group("tooling", "Language tooling", "development-typescript"),
            _group("editors", "Editors and IDEs", "development-javascript-vscode", "development-javascript-zed", "development-webstorm"),
        ],
        [
            "Node.js, Bun and Deno can coexist; none is forced as a global default.",
            "Package managers are individually selectable.",
        ],
        [
            {
                "id": "default-package-manager",
                "label": "Preferred package manager",
                "type": "choice",
                "default": "npm",
                "options": [{"id": "npm", "label": "npm"}, {"id": "pnpm", "label": "pnpm"}, {"id": "yarn", "label": "Yarn"}, {"id": "bun", "label": "Bun"}],
                "description": "Preference only; choose the corresponding package manager above to install it.",
            },
        ],
    ),
    _profile(
        "development.python", "development", "Python",
        "Python runtime, package/environment tools, notebooks, linting and editors.",
        [
            _group("runtime", "Runtime", "development-python", "development-python-pip"),
            _group("tooling", "Project and analysis tools", "development-uv", "development-pipx", "development-poetry", "development-jupyter", "development-python-lint"),
            _group("editors", "Editors and IDEs", "development-python-vscode", "development-python-zed", "development-pycharm"),
        ],
        [
            "Python and pip are independently selectable.",
            "uv, pipx, Poetry and JupyterLab do not replace the system Python runtime.",
        ],
        [
            {
                "id": "preferred-env-tool",
                "label": "Preferred project environment tool",
                "type": "choice",
                "default": "venv",
                "options": [{"id": "venv", "label": "venv"}, {"id": "uv", "label": "uv"}, {"id": "poetry", "label": "Poetry"}],
                "description": "Preference only; select the corresponding tool above to install it.",
            },
        ],
    ),
    _profile(
        "development.cpp", "development", "C / C++",
        "C and C++ compilers, build systems, debuggers and IDE choices.",
        [
            _group("compilers", "Compilers", "development-gcc", "development-clang"),
            _group("build", "Build systems", "development-cpp-cmake", "development-cpp-ninja"),
            _group("debugging", "Debugging", "development-cpp-debug"),
            _group("editors", "Editors and IDEs", "development-cpp-vscode", "development-cpp-zed", "development-clion"),
        ],
        [
            "GCC and Clang can coexist.",
            "Build tools and debuggers are independently selectable.",
        ],
        [
            {
                "id": "default-compiler",
                "label": "Preferred C/C++ compiler",
                "type": "choice",
                "default": "gcc",
                "options": [{"id": "gcc", "label": "GCC"}, {"id": "clang", "label": "Clang"}],
                "description": "Saved preference; it does not change alternatives or existing project build files.",
            },
        ],
    ),
    _profile(
        "development.java", "development", "Java",
        "OpenJDK development kits, JVM build tools and editor choices.",
        [
            _group("toolchain", "JDKs", "development-jdk-17", "development-jdk-21"),
            _group("build", "Build tools", "development-gradle", "development-maven"),
            _group("editors", "Editors and IDEs", "development-java-vscode", "development-java-zed", "development-intellij"),
        ],
        [
            "Multiple JDK versions can coexist.",
            "Gradle and Maven are independent build-tool selections.",
        ],
        [
            {
                "id": "default-jdk",
                "label": "Preferred JDK",
                "type": "choice",
                "default": "21",
                "options": [{"id": "17", "label": "JDK 17"}, {"id": "21", "label": "JDK 21"}],
                "description": "Preference only; choose the corresponding JDK above to install it.",
            },
        ],
    ),
    _profile(
        "development.dotnet", "development", ".NET",
        ".NET SDK, runtimes, ASP.NET Core and editor options.",
        [
            _group("toolchain", "SDK and runtimes", "development-dotnet-sdk", "development-dotnet-runtime", "development-aspnet-runtime"),
            _group("editors", "Editors and IDEs", "development-dotnet-vscode", "development-dotnet-zed", "development-rider"),
        ],
        [
            "SDK and runtime selections are separate and optional.",
            "ASP.NET Core runtime is not installed unless selected.",
        ],
        [
            {
                "id": "include-aspnet",
                "label": "Prefer ASP.NET Core workloads",
                "type": "boolean",
                "default": False,
                "description": "Records a preference for ASP.NET-oriented project setup.",
            },
        ],
    ),
]


CONFIG = {
    "api_version": 1,
    "core": {
        "audio": {"provider": "pipewire", "configurable": False},
        "bluetooth": {"provider": "bluez", "configurable": False},
        "network": {
            "default": "NetworkManager",
            "wifi_fallback": "iwd",
            "configurable": False,
        },
    },
    "environment_profiles": _ENVIRONMENT_PROFILES,
    "domains": {
        "environments": {
            "scope": "system", "selection": "multiple", "advanced": False,
            "label": "Environments",
            "description": "Choose environment components. Profiles are grouped in the N0ctOS UI; each component remains independently selectable.",
            "options": _ENVIRONMENT_COMPONENTS,
        },
        **_SESSION_DOMAINS,
        "sessions": {"scope": "system", "selection": "multiple", "advanced": False, "options": {}},
        "applications": {
            "scope": "system",
            "selection": "multiple",
            "advanced": False,
            "label": "Browsers",
            "description": "Install and track the supported web browsers.",
            "default": ["chromium"],
            "options": {
                "chromium": {
                    "label": "Chromium",
                    "description": "Required browser included with every fresh N0ctOS installation.",
                    "requires": [],
                    "conflicts": [],
                    "patches": {
                        "add": ["applications/chromium.add.yaml"],
                        "remove": ["applications/chromium.remove.yaml"],
                    },
                },
                "firefox": {
                    "label": "Firefox",
                    "description": "Optional additional browser from the official Arch repositories.",
                    "requires": [],
                    "conflicts": [],
                    "patches": {
                        "add": ["applications/firefox.add.yaml"],
                        "remove": ["applications/firefox.remove.yaml"],
                    },
                },
            },
        },
        "power_profiles": {"scope": "system", "selection": "single", "advanced": False, "options": {}},
        "automatic_updates": {"scope": "system", "selection": "single", "advanced": False, "options": {}},
        "zram": {
            "scope": "system",
            "selection": "single",
            "advanced": False,
            "default": "enabled",
            "label": "ZRAM",
            "description": "Compressed-memory swap backed by systemd-zram-generator.",
            "options": {
                "enabled": {
                    "label": "Enable ZRAM",
                    "description": "Install systemd-zram-generator and configure a compressed-memory swap device.",
                    "requires": [],
                    "conflicts": [],
                    "patches": {
                        "add": ["zram/zram-generator.add.yaml"],
                        "remove": ["zram/zram-generator.remove.yaml"],
                    },
                },
            },
        },
        "hardware": {
            "scope": "system", "selection": "automatic-or-manual",
            "advanced": True, "default": "auto", "options": {},
        },
        "kernels": {
            "scope": "system", "selection": "multiple",
            "advanced": True, "default": ["linux-zen"], "options": {},
        },
        "security": {"scope": "system", "selection": "policy", "advanced": True, "options": {}},
        "services": {"scope": "system", "selection": "multiple", "advanced": True, "options": {}},
        "development": {"scope": "system", "selection": "multiple", "advanced": True, "options": {}},
        "keybindings": {
            "scope": "user", "selection": "frontend", "advanced": False,
            "cli_editable": False, "frontend_required": "N0ct Setup UI", "options": {},
        },
    },
}


def export_catalog() -> dict:
    return deepcopy(CONFIG)
