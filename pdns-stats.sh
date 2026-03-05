#!/bin/bash
# PowerDNS connection stats: handling, waiting, max, failed
# Usage: ./pdns-stats.sh [--watch] [--loop N]

parse_stat() {
    pdns_control show '*' 2>/dev/null | tr ',' '\n' | grep -E "^${1}=" | cut -d= -f2
}

get_config() {
    grep -E "^${1}=" /etc/pdns/pdns.conf 2>/dev/null | tail -1 | cut -d= -f2
}

show_stats() {
    local waiting qsize open_tcp timedout overload servfail max_queue
    waiting=$(parse_stat 'qsize-q')
    open_tcp=$(parse_stat 'open-tcp-connections')
    timedout=$(parse_stat 'timedout-packets')
    overload=$(parse_stat 'overload-drops')
    servfail=$(parse_stat 'servfail-packets')
    max_queue=$(get_config 'max-queue-length')

    # distributor-threads = max concurrent handling
    local dist_threads
    dist_threads=$(get_config 'distributor-threads')
    dist_threads=${dist_threads:-8}

    # Handling: when queue has items, workers are busy; approx = min(threads, total_active)
    # We don't have "currently processing" - use workers as capacity
    local handling
    if [[ -n "$waiting" && "$waiting" -gt 0 ]]; then
        handling=$dist_threads
    else
        handling=0
    fi

    waiting=${waiting:-0}
    open_tcp=${open_tcp:-0}
    timedout=${timedout:-0}
    overload=${overload:-0}
    servfail=${servfail:-0}
    max_queue=${max_queue:-50000}

    local failed=$((timedout + overload))

    if [[ "$1" == "--json" ]]; then
        echo "{\"handling\":$handling,\"waiting\":$waiting,\"max_queue\":$max_queue,\"failed\":$failed,\"timedout\":$timedout,\"overload_drops\":$overload,\"servfail\":$servfail,\"open_tcp\":$open_tcp}"
        return
    fi

    printf "%-18s %s\n" "Max queue:" "$max_queue"
    printf "%-18s %s\n" "Handling:" "$handling"
    printf "%-18s %s\n" "Waiting:" "$waiting"
    printf "%-18s %s\n" "Failed (total):" "$failed"
    printf "  %-16s %s\n" "  (timedout):" "$timedout"
    printf "  %-16s %s\n" "  (overload):" "$overload"
    printf "%-18s %s\n" "Servfail:" "$servfail"
    printf "%-18s %s\n" "Open TCP:" "$open_tcp"
}

# Track peak waiting for --watch
peak_waiting=0

watch_mode() {
    local interval=${1:-1}
    while true; do
        clear 2>/dev/null || true
        echo "=== PowerDNS stats $(date '+%Y-%m-%d %H:%M:%S') ==="
        echo ""
        show_stats

        local w
        w=$(parse_stat 'qsize-q')
        w=${w:-0}
        [[ "$w" -gt "$peak_waiting" ]] && peak_waiting=$w
        echo ""
        echo "Peak waiting (this session): $peak_waiting"
        sleep "$interval"
    done
}

case "${1:-}" in
    --watch)
        watch_mode "${2:-1}"
        ;;
    --loop)
        for i in $(seq 1 "${2:-5}"); do
            echo "--- Sample $i ---"
            show_stats
            echo ""
            sleep 1
        done
        ;;
    --json)
        show_stats --json
        ;;
    *)
        show_stats
        ;;
esac
