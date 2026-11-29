// Activity 2.1: stream interval sketches, benchmark the cache and measure exact map storage.
// Each mode writes CSV or JSON for the Python analysis.
#include "../cache.hpp"

#include <array>
#include <bit>
#include <chrono>
#include <fstream>
#include <iostream>
#include <iomanip>
#include <span>
#include <string>
#include <unordered_map>
#include <utility>

namespace {
constexpr uint64_t second = 1'000'000;
constexpr std::size_t rows = 512;
constexpr std::array durations{10, 30, 60, 120};
constexpr std::array widths{32, 128, 512};

// Match the 24-byte pcap2bin layout: microsecond timestamp, IPv4 addresses and packet fields.
// Only timestamp and destination are used here. No padding is stored in the trace.
#pragma pack(push, 1)
struct Record {
    uint64_t timestamp;
    uint32_t src, dst;
    uint16_t sport, dport, length;
    uint8_t protocol, flags;
};
#pragma pack(pop)
static_assert(sizeof(Record) == 24);
static_assert(std::endian::native == std::endian::little);

// Both arguments are in microseconds. Subtract one to keep right-edge packets in their interval.
// Elapsed time zero is the special case assigned to interval 1.
uint64_t interval(uint64_t elapsed, uint64_t width) {
    return elapsed == 0 ? 1 : (elapsed - 1) / width + 1;
}

// Register receives one destination IP; Close receives the interval index and packet count.
// A nonzero limit stops after closing that interval, before registering the triggering packet.
template<class Register, class Close>
void scan(const char* path, uint64_t width, uint64_t limit, Register record, Close close) {
    std::ifstream input(path, std::ios::binary);
    if (!input) throw std::runtime_error("Cannot open trace");
    std::array<Record, 4096> block;
    uint64_t first = 0, last = 0, q = 1, count = 0;
    bool started = false;
    while (input.read(reinterpret_cast<char*>(block.data()), sizeof(block)) || input.gcount()) {
        if (input.gcount() % sizeof(Record)) throw std::runtime_error("Incomplete record");
        const auto size = static_cast<std::size_t>(input.gcount()) / sizeof(Record);
        for (std::size_t i = 0; i < size; ++i) {
            const auto [timestamp, src, dst, sport, dport, length, protocol, flags] = block[i];
            if (!started) {
                first = timestamp;
                started = true;
            } else if (timestamp < last) {
                throw std::runtime_error("Out-of-order timestamp");
            }
            last = timestamp;
            const auto target = interval(timestamp - first, width);
            // Close every interval crossed, including gaps with zero packets.
            while (q < target) {
                close(q, count);
                if (q == limit) return;
                ++q;
                count = 0;
            }
            record(dst);
            ++count;
        }
    }
    // EOF leaves the current interval open, even when its last packet sits on the right edge.
    if (input.bad() || !started) throw std::runtime_error("Unreadable or empty trace");
    if (limit) throw std::runtime_error("Trace does not close requested benchmark interval");
}

// For the supported even widths, average the two middle absolute coordinate differences.
// All vectors passed here share weights, and the first k rows give the k-row estimate.
double median_distance(std::span<const double> a, std::span<const double> b, std::size_t k) {
    std::vector<double> differences(k);
    for (std::size_t j = 0; j < k; ++j) differences[j] = std::abs(a[j] - b[j]);
    std::sort(differences.begin(), differences.end());
    return (differences[k / 2 - 1] + differences[k / 2]) * 0.5;
}

// Accuracy pass: retain the current and previous completed coordinate sums per duration.
struct Window {
    std::array<double, rows> values{};
    uint64_t packets = 0;
};

// With direct=0, combine aligned 10-second sketches. A nonzero duration runs a direct check.
// Output one row for each closed consecutive pair and prefix width.
void accuracy(const char* path, uint64_t seed, std::size_t capacity, unsigned direct) {
    CauchySketch sketch(rows, seed);
    DirectCache cache(capacity);
    std::array<Window, durations.size()> current{}, previous{};
    const unsigned base = direct ? direct : 10;
    std::cout << "T,k,seed,q,N_q,N_previous,estimated_L1\n";
    scan(path, base * second, 0, [&](uint32_t ip) { cache.registrar(sketch, ip); },
         [&](uint64_t q, uint64_t count) {
        // Transfer pending counts before using the vector or clearing it for the next interval.
        cache.vaciar(sketch);
        for (std::size_t index = 0; index < durations.size(); ++index) {
            const auto duration = static_cast<unsigned>(durations[index]);
            if (direct && duration != direct) continue;
            const auto group = duration / base;
            auto& accumulated = current[index];
            const auto& prior = previous[index];
            // By linearity, add coordinate vectors before taking differences or medians.
            for (std::size_t j = 0; j < rows; ++j) accumulated.values[j] += sketch.vectorY()[j];
            accumulated.packets += count;
            if (q % group) continue;
            const auto end = q / group;
            if (end >= 2) {
                for (auto k : widths) {
                    std::cout << duration << ',' << k << ',' << seed << ',' << end << ','
                              << accumulated.packets << ',' << prior.packets << ','
                              << median_distance(accumulated.values, prior.values, k) << '\n';
                }
            }
            previous[index] = accumulated;
            accumulated = {};
        }
        sketch.reiniciar();
    });
}

// Benchmarks use direct 60-second intervals and report one sample for a fixed seed and capacity.
// limit is the number of intervals to close and include in the measured packet count.
void benchmark(const char* path, uint64_t seed, std::size_t capacity, uint64_t limit) {
    CauchySketch current(rows, seed), previous(rows, seed);
    DirectCache cache(capacity);
    uint64_t packets = 0, updates = 0, flushes = 0, closed = 0;
    std::vector<double> distances;
    std::vector<double> first;
    // Time input, registration, flushing and estimation. Serialize after stopping the clock.
    const auto start = std::chrono::steady_clock::now();
    scan(path, 60 * second, limit, [&](uint32_t ip) { cache.registrar(current, ip); },
         [&](uint64_t q, uint64_t count) {
        // The counter delta isolates updates triggered by the final flush of this interval.
        const auto before = cache.llamadasActualizar();
        cache.vaciar(current);
        flushes += cache.llamadasActualizar() - before;
        updates += cache.llamadasActualizar();
        if (count != cache.paquetes()) throw std::logic_error("Cache packet count mismatch");
        packets += count;
        cache.reiniciarMetricas();
        distances.push_back(CauchySketch::estimarDistancia(current, previous));
        if (q == 1) first = current.vectorY();
        std::swap(current, previous);
        current.reiniciar();
        closed = q;
    });
    const auto elapsed = std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
    if (!closed || !packets || updates > packets || (!capacity && updates != packets))
        throw std::runtime_error("Invalid benchmark counters");
    std::cout << "{\"packets\":" << packets << ",\"updates\":" << updates
              << ",\"flush_updates\":" << flushes << ",\"intervals\":" << closed
              << ",\"seconds\":" << elapsed << ",\"first_rows\":[";
    for (std::size_t j = 0; j < first.size(); ++j) std::cout << (j ? "," : "") << first[j];
    std::cout << "],\"distances\":[";
    for (std::size_t j = 0; j < distances.size(); ++j)
        std::cout << (j ? "," : "") << distances[j];
    std::cout << "]}\n";
}

// Exact memory replay: track live allocation requests for both hash tables.
struct Allocation {
    std::size_t bytes = 0;
};

// Rebound allocator counts both node and bucket requests made by libstdc++.
template<class T>
struct CountingAllocator {
    using value_type = T;
    Allocation* storage;
    explicit CountingAllocator(Allocation& count) : storage(&count) {}
    template<class U> CountingAllocator(const CountingAllocator<U>& other) : storage(other.storage) {}
    T* allocate(std::size_t n) {
        T* result = std::allocator<T>{}.allocate(n);
        storage->bytes += n * sizeof(T);
        return result;
    }
    void deallocate(T* data, std::size_t n) {
        storage->bytes -= n * sizeof(T);
        std::allocator<T>{}.deallocate(data, n);
    }
    template<class U> bool operator==(const CountingAllocator<U>& other) const {
        return storage == other.storage;
    }
};

// Replay exact_ref insertion and move behavior using an instrumented allocator.
// Report distinct keys, buckets and live bytes at closure, excluding transient rehash peaks.
void memory(const char* path, unsigned duration) {
    using Key = uint32_t;
    using Allocator = CountingAllocator<std::pair<const Key, uint64_t>>;
    using Map = std::unordered_map<Key, uint64_t, std::hash<Key>, std::equal_to<Key>, Allocator>;
    using OriginalMap = std::unordered_map<Key, uint64_t>;
    Allocation allocation;
    Map current{Allocator(allocation)}, previous{Allocator(allocation)};
    uint64_t prior_packets = 0;
    std::cout << "q,N_q,N_previous,distinct_current,distinct_previous,current_buckets,"
                 "previous_buckets,requested_bytes,map_object_bytes\n";
    scan(path, duration * second, 0, [&](Key ip) { ++current[ip]; },
         [&](uint64_t q, uint64_t count) {
        std::cout << q << ',' << count << ',' << prior_packets << ',' << current.size() << ','
                  << previous.size() << ',' << current.bucket_count() << ',' << previous.bucket_count()
                  << ',' << allocation.bytes << ',' << 2 * sizeof(OriginalMap) << '\n';
        previous = std::move(current);
        current.clear();
        prior_packets = count;
    });
}

uint64_t number(const char* text) {
    std::size_t end = 0;
    if (*text < '0' || *text > '9') throw std::invalid_argument("Expected unsigned integer");
    const auto result = std::stoull(text, &end);
    if (text[end]) throw std::invalid_argument("Expected unsigned integer");
    return result;
}

unsigned duration(const char* text) {
    const auto t = number(text);
    for (auto allowed : durations) if (t == static_cast<unsigned>(allowed)) return allowed;
    throw std::invalid_argument("Unsupported interval duration");
}

// Check that row weights depend on seed and row index, then force hits and evictions.
void self_test() {
    for (const auto seed : {42, 123, 456, 789, 2026}) {
        for (const auto k : widths) {
            CauchySketch large(rows, seed), small(k, seed);
            for (auto ip : {0u, 0xc0a80001u, 0xffffffffu}) {
                large.actualizar(ip, 13);
                small.actualizar(ip, 13);
            }
            if (!std::equal(small.vectorY().begin(), small.vectorY().end(), large.vectorY().begin()))
                throw std::runtime_error("Prefix mismatch");
        }
    }
    CauchySketch direct(rows, 42), cached(rows, 42);
    DirectCache cache(1);
    for (auto ip : {0u, 0u, 1u, 1u, 3u}) {
        direct.actualizar(ip);
        cache.registrar(cached, ip);
    }
    if (cache.paquetes() != 5 || cache.llamadasActualizar() != 2)
        throw std::runtime_error("Eviction count mismatch");
    cache.vaciar(cached);
    cache.vaciar(cached); // The second flush must issue no update calls.
    if (cache.llamadasActualizar() != 3 || CauchySketch::estimarDistancia(direct, cached) > 1e-13)
        throw std::runtime_error("Flush mismatch");
    std::cout << "Prefix, eviction and idempotent flush checks passed\n";
}
} // namespace

int main(int argc, char** argv) {
    try {
        const std::string mode = argc > 1 ? argv[1] : "";
        std::cout << std::setprecision(17);
        if (mode == "sizes" && argc == 2) {
            std::cout << "{\"double\":" << sizeof(double) << ",\"row_seed\":" << sizeof(uint64_t)
                      << ",\"entry\":" << sizeof(DirectCache::Entry)
                      << ",\"entry_count_offset\":" << offsetof(DirectCache::Entry, cuenta)
                      << ",\"sketch_object\":" << sizeof(CauchySketch)
                      << ",\"cache_object\":" << sizeof(DirectCache)
                      << ",\"accuracy_windows\":" << 2 * durations.size() * sizeof(Window)
                      << ",\"scan_buffer\":" << 4096 * sizeof(Record) << "}\n";
        } else if (mode == "test" && argc == 2) {
            self_test();
        } else if (mode == "accuracy" && (argc == 5 || argc == 6)) {
            accuracy(argv[2], number(argv[3]), number(argv[4]), argc == 6 ? duration(argv[5]) : 0);
        } else if (mode == "memory" && argc == 4) {
            memory(argv[2], duration(argv[3]));
        } else if (mode == "benchmark" && argc == 6) {
            benchmark(argv[2], number(argv[3]), number(argv[4]), number(argv[5]));
        } else {
            throw std::invalid_argument("Use sizes, test, accuracy TRACE SEED B [T], memory TRACE T, or benchmark TRACE SEED B LIMIT");
        }
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
