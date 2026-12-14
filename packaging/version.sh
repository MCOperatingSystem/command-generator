#!/usr/bin/bash
# The package version: the release's tag when it is a version (v1.2.3, 1.2), else the
# VERSION file; builds that are not releases get a dated snapshot number.
tag=${RELEASE_TAG:-}
if [[ -n $tag ]]; then
    t=${tag#v}
    if [[ $t =~ ^[0-9]+\.[0-9]+(\.[0-9]+)*$ ]]; then
        echo "$t"
    else
        cat "$(dirname "$0")/../VERSION"
    fi
else
    echo "0.0.$(date -u +%Y%m%d%H%M)"
fi
