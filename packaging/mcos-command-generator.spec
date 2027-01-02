Name:           mcos-command-generator
Version:        %{?app_version}%{!?app_version:0.1.0}
Release:        1%{?dist}
Summary:        Build any Minecraft command by picking from lists
License:        GPL-3.0-or-later
URL:            https://github.com/MCOperatingSystem/command-generator
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch
BuildRequires:  desktop-file-utils
Requires:       python3
Requires:       python3-pyqt6

%description
Every command of Minecraft Java Edition 1.14 to the newest release, with
builders for give (names, lore, enchantments) and summon (names, gear,
effects), in the right syntax for the version you play.

%prep
%autosetup

%build

%install
install -Dm755 src/mcos-command-generator %{buildroot}%{_bindir}/mcos-command-generator
install -Dm644 -t %{buildroot}%{_datadir}/mcos-command-generator src/mcgen_*.py
install -Dm644 -t %{buildroot}%{_datadir}/mcos-command-generator/data data/minecraft/*.json.gz
install -Dm644 data/mcos-command-generator.desktop %{buildroot}%{_datadir}/applications/mcos-command-generator.desktop
install -Dm644 data/mcos-command-generator.svg %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/mcos-command-generator.svg

%check
desktop-file-validate %{buildroot}%{_datadir}/applications/mcos-command-generator.desktop

%files
%license LICENSE
%doc README.md
%{_bindir}/mcos-command-generator
%{_datadir}/mcos-command-generator/
%{_datadir}/applications/mcos-command-generator.desktop
%{_datadir}/icons/hicolor/scalable/apps/mcos-command-generator.svg
