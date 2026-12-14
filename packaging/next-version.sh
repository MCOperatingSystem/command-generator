#!/usr/bin/bash
# Version of the next automatic release: the VERSION file when it is newer than the
# last release, else the last release with its last number plus one.
# Usage: next-version.sh FILE_VERSION [LAST_RELEASE_VERSION]
file=$1
last=${2:-}
if [[ -z $last ]] || [[ $(printf '%s\n%s\n' "$last" "$file" | sort -V | tail -1) == "$file" && $file != "$last" ]]; then
    echo "$file"
else
    echo "${last%.*}.$(( ${last##*.} + 1 ))"
fi
