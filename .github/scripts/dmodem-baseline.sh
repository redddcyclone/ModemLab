#!/usr/bin/env bash
# CI-only diagnostic; keep both revisions and every failure visible.
ROOT="$(pwd)"
result=0

for variant in reference candidate; do
    (
        cd "$ROOT/$variant" || exit 1
        mkdir -p artifacts || exit 1
        summary="$PWD/artifacts/comparison.tsv"
        printf 'profile\treturncode\n' > "$summary"
        git rev-parse HEAD > artifacts/modemlab-revision.txt
        git -C D-Modem rev-parse HEAD > artifacts/dmodem-revision.txt

        echo "===== $variant BUILD ====="
        ./lab build dmodem
        rc=$?
        printf 'build\t%s\n' "$rc" >> "$summary"
        if [ "$rc" -ne 0 ]; then
            exit "$rc"
        fi
        ./lab provenance > artifacts/provenance.json
        grep -E '^(CMAKE_(C|CXX)_COMPILER:|CMAKE_BUILD_TYPE:|DMODEM_LIBRE:|DMODEM_LIBRE_REPO:|DMODEM_LIBRE_TAG:|DMODEM_CRYPTO:)' \
            D-Modem/build/CMakeCache.txt > artifacts/build-options.txt || :
        failed=0
        run_case() {
            local name="$1" rc
            shift
            echo "===== $variant / $name ====="
            MODEMLAB_ARTIFACT_DIR="$PWD/artifacts/$name" \
                ./lab "$@" > "artifacts/$name.console.log" 2>&1
            rc=$?
            printf '%s\t%s\n' "$name" "$rc" >> "$summary"
            echo "[$variant/$name] rc=$rc"
            if [ "$rc" -ne 0 ]; then
                failed=1
            fi
        }
        run_case v34 run dmodem dmodem --mode v34 --error-control lapm --size 16K --timeout 180
        run_case v92-quick run dmodem dmodem --mode v92 --v92-training quick --error-control auto --size 16K --timeout 180
        run_case clear-lapm run dmodem dmodem --mode clear --error-control lapm --size 16K --timeout 180
        run_case clear-raw run dmodem dmodem --mode clear --error-control raw --size 4K --timeout 180
        run_case reference-srtp protocol srtp
        cat "$summary"
        test "$failed" -eq 0
    )
    rc=$?
    if [ "$rc" -ne 0 ]; then
        result=1
    fi
done
test "$result" -eq 0
