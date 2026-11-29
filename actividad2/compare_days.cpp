// Activity 2.2: stream matching intervals and count the complete traces exactly.
#include "../cache.hpp"

#include <array>
#include <bit>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <unordered_map>

namespace {
namespace fs = std::filesystem;
constexpr std::array days{25, 26, 30};
using Count = uint64_t;
using Counts = std::unordered_map<uint32_t, Count>;
using Clock = std::chrono::steady_clock;

#pragma pack(push, 1)
struct Packet {
    uint64_t timestamp;
    uint32_t src, dst;
    uint16_t sport, dport, length;
    uint8_t proto, flags;
};
#pragma pack(pop)
static_assert(sizeof(Packet) == 24 && std::endian::native == std::endian::little);

class Trace {
    std::ifstream input;
public:
    Packet packet{};
    bool available = false;
    uint64_t first = 0;
    uint64_t last = 0;
    Count total = 0;

    explicit Trace(const char* path) : input(path, std::ios::binary) {
        if (!input) throw std::runtime_error("Cannot open trace");
        next();
        if (!available) throw std::runtime_error("Empty trace");
        first = packet.timestamp;
    }

    void next() {
        available = bool(input.read(reinterpret_cast<char*>(&packet), sizeof packet));
        if (!available) {
            if (input.bad() || !input.eof() || input.gcount()) throw std::runtime_error("Invalid trace record");
            return;
        }
        if ((packet.flags & 32) || packet.timestamp < last) {
            throw std::runtime_error("Expected ordered IPv4 records");
        }
        last = packet.timestamp;
        ++total;
    }

    uint64_t interval(uint64_t width) const {
        const auto elapsed = packet.timestamp - first;
        // Same right-closed rule as Activity 2.1, including the first packet at elapsed zero.
        return elapsed ? (elapsed - 1) / width + 1 : 1;
    }
};

std::ofstream output(const fs::path& path, const char* header = "") {
    std::ofstream out;
    out.exceptions(std::ios::failbit | std::ios::badbit);
    out.open(path, std::ios::binary);
    out << std::setprecision(17) << header;
    return out;
}

Count difference(Count a, Count b) { return a < b ? b - a : a - b; }

Count distance(const Counts& a, const Counts& b) {
    Count sum = 0;
    for (const auto& [ip, count] : a) {
        const auto other = b.find(ip);
        sum += difference(count, other == b.end() ? 0 : other->second);
    }
    for (const auto& [ip, count] : b) {
        if (!a.contains(ip)) sum += count;
    }
    return sum;
}

struct Projection {
    CauchySketch sketch;
    DirectCache cache;
    Projection(std::size_t k, uint64_t seed, std::size_t capacity) : sketch(k, seed), cache(capacity) {}
    void record(uint32_t ip) { cache.registrar(sketch, ip); }
    void emit(std::ostream& out, int day, uint64_t q, Count n, bool closed) {
        // Even the final open interval is flushed, for the complete trace only.
        if (cache.paquetes() != n) throw std::logic_error("Sketch packet count mismatch");
        cache.vaciar(sketch);
        out << day << ',' << q << ',' << n << ',' << closed << ',' << sketch.sigma();
        for (double row : sketch.vectorY()) out << ',' << row;
        out << '\n';
        sketch.reiniciar();
        cache.reiniciarMetricas();
    }
};

// Spill one packed count per (interval, destination), partitioned by the low IPv4 byte.
// For each partition only the remaining 24 address bits index the exact accumulators.
constexpr std::size_t partitions = 256;
constexpr std::size_t slots = 1u << 24;
struct Spill { uint32_t address, day; Count count; };
static_assert(sizeof(Spill) == 16);

fs::path shard(const fs::path& out, unsigned index) { return out / std::to_string(index); }

void intervals(const std::array<const char*, 3>& paths, const fs::path& out,
               uint64_t width, std::size_t k, std::size_t capacity, uint64_t seed, uint64_t other) {
    std::array streams{Trace(paths[0]), Trace(paths[1]), Trace(paths[2])};
    std::array<Counts, 3> counts;
    std::array projections{Projection(k, seed, capacity), Projection(k, seed, capacity),
                           Projection(k, seed, capacity)};
    Projection different(k, other, capacity);
    std::array<std::ofstream, partitions> shards;
    for (unsigned i = 0; i < partitions; ++i) shards[i] = output(shard(out / "scratch", i));
    auto sketches = output(out / "sketches.csv", "day,q,packets,closed,seed");
    for (std::size_t row = 0; row < k; ++row) sketches << ",y" << row;
    sketches << '\n';
    auto exact = output(out / "exact.csv", "day_a,day_b,q,n_a,n_b,exact_l1\n");
    auto coverage = output(out / "coverage.csv", "day,start_us,duration_us,packets,intervals,closed\n");
    for (uint64_t q = 1; streams[0].available || streams[1].available || streams[2].available; ++q) {
        std::array<Count, 3> packets{};
        std::array<bool, 3> closed{};
        for (std::size_t i = 0; i < days.size(); ++i) {
            auto& stream = streams[i];
            counts[i].clear();
            if (!stream.available) continue;
            while (stream.available && stream.interval(width) == q) {
                const auto ip = stream.packet.dst;
                ++counts[i][ip];
                ++packets[i];
                projections[i].record(ip);
                if (i == 1) different.record(ip);
                stream.next();
            }
            closed[i] = stream.available;
            projections[i].emit(sketches, days[i], q, packets[i], closed[i]);
            if (i == 1) different.emit(sketches, days[i], q, packets[i], closed[i]);
            for (const auto& [ip, count] : counts[i]) {
                const Spill item{ip, static_cast<uint32_t>(i), count};
                shards[ip & 255u].write(reinterpret_cast<const char*>(&item), sizeof item);
            }
            if (!closed[i]) {
                coverage << days[i] << ',' << stream.first << ',' << stream.last - stream.first
                         << ',' << stream.total << ',' << q << ',' << q - 1 << '\n';
            }
        }
        for (std::size_t i = 0; i < 2; ++i) {
            if (closed[i] && closed[i + 1]) {
                exact << days[i] << ',' << days[i + 1] << ',' << q << ',' << packets[i] << ','
                      << packets[i + 1] << ',' << distance(counts[i], counts[i + 1]) << '\n';
            }
        }
    }
    for (auto& file : shards) file.close();
    sketches.close();
    exact.close();
    coverage.close();
}

struct Contributor {
    uint32_t ip;
    std::array<Count, 3> counts;
};

std::vector<Contributor> complete(const fs::path& out) {
    std::array<std::vector<Count>, 3> totals;
    for (auto& table : totals) table.resize(slots);
    std::vector<uint32_t> touched;
    std::array<Count, 3> packets{};
    std::array<Count, 2> l1{};
    std::array<std::vector<Contributor>, 2> best;
    for (unsigned part = 0; part < partitions; ++part) {
        const auto path = shard(out / "scratch", part);
        std::ifstream input(path, std::ios::binary);
        if (!input) throw std::runtime_error("Missing exact count partition");
        Spill item{};
        while (input.read(reinterpret_cast<char*>(&item), sizeof item)) {
            const auto index = item.address >> 8;
            if (!(totals[0][index] || totals[1][index] || totals[2][index])) touched.push_back(index);
            totals.at(item.day)[index] += item.count;
            packets.at(item.day) += item.count;
        }
        if (input.bad() || !input.eof() || input.gcount()) throw std::runtime_error("Invalid exact partition");
        input.close();
        fs::remove(path);
        for (auto index : touched) {
            Contributor row{(index << 8) | part, {totals[0][index], totals[1][index], totals[2][index]}};
            for (auto& table : totals) table[index] = 0;
            for (std::size_t p = 0; p < 2; ++p) {
                auto contribution = [p](const Contributor& r) {
                    return difference(r.counts[p], r.counts[p + 1]);
                };
                const auto delta = contribution(row);
                l1[p] += delta;
                auto& top = best[p];
                auto better = [&](const Contributor& a, const Contributor& b) {
                    if (contribution(a) != contribution(b)) return contribution(a) > contribution(b);
                    return a.ip < b.ip;
                };
                if (delta && (top.size() < 10 || better(row, top.back()))) {
                    top.insert(std::lower_bound(top.begin(), top.end(), row, better), row);
                    if (top.size() > 10) top.pop_back();
                }
            }
        }
        touched.clear();
    }
    auto exact = output(out / "exact_full.csv", "day_a,day_b,q,n_a,n_b,exact_l1\n");
    auto top = output(out / "top_ips.csv", "day_a,day_b,rank,ip,n25,n26,n30\n");
    for (std::size_t p = 0; p < 2; ++p) {
        exact << days[p] << ',' << days[p + 1] << ",0," << packets[p] << ',' << packets[p + 1]
              << ',' << l1[p] << '\n';
        unsigned rank = 0;
        for (const auto& row : best[p]) {
            top << days[p] << ',' << days[p + 1] << ',' << ++rank << ',' << row.ip;
            for (auto n : row.counts) top << ',' << n;
            top << '\n';
        }
    }
    exact.close();
    top.close();
    return best[1];
}

void characterize(const std::array<const char*, 3>& paths, const fs::path& out,
                  const std::vector<Contributor>& top) {
    auto protocols = output(out / "protocols.csv", "day,ip,protocol,packets,unavailable_ports\n");
    auto ports = output(out / "ports.csv", "day,ip,protocol,direction,port,packets\n");
    std::unordered_map<uint32_t, std::size_t> selected;
    for (std::size_t i = 0; i < top.size(); ++i) selected.emplace(top[i].ip, i);
    constexpr std::size_t port_count = 65536;
    for (std::size_t day = 0; day < days.size(); ++day) {
        std::vector<std::array<Count, 256>> counts(top.size()), missing(top.size());
        std::vector<Count> transport(top.size() * 4 * port_count);
        Trace trace(paths[day]);
        while (trace.available) {
            const auto& packet = trace.packet;
            if (const auto hit = selected.find(packet.dst); hit != selected.end()) {
                const auto index = hit->second;
                ++counts[index][packet.proto];
                if (packet.proto == 6 || packet.proto == 17) {
                    if (packet.sport == 0 && packet.dport == 0) {
                        // The converter cannot distinguish missing ports from a genuine zero pair.
                        ++missing[index][packet.proto];
                    } else {
                        const auto offset = (index * 4 + (packet.proto == 17 ? 2 : 0)) * port_count;
                        ++transport[offset + packet.sport];
                        ++transport[offset + port_count + packet.dport];
                    }
                }
            }
            trace.next();
        }
        for (std::size_t i = 0; i < top.size(); ++i) {
            Count total = 0;
            for (unsigned proto = 0; proto < 256; ++proto) {
                total += counts[i][proto];
                if (counts[i][proto]) protocols << days[day] << ',' << top[i].ip << ',' << proto
                    << ',' << counts[i][proto] << ',' << missing[i][proto] << '\n';
            }
            if (total != top[i].counts[day]) throw std::runtime_error("Selected IP count mismatch");
            for (unsigned group = 0; group < 4; ++group) {
                for (unsigned port = 0; port < port_count; ++port) {
                    const auto count = transport[(i * 4 + group) * port_count + port];
                    if (count) ports << days[day] << ',' << top[i].ip << ',' << (group < 2 ? 6 : 17)
                        << ',' << (group % 2 ? "destination" : "source") << ',' << port << ',' << count << '\n';
                }
            }
        }
    }
    protocols.close();
    ports.close();
}

double seconds(Clock::time_point from, Clock::time_point to) {
    return std::chrono::duration<double>(to - from).count();
}

uint64_t number(const char* text) {
    std::size_t length = 0;
    const auto value = std::stoull(text, &length);
    if (*text < '0' || *text > '9' || text[length]) throw std::invalid_argument("Invalid unsigned integer");
    return value;
}
}

int main(int argc, char** argv) {
    try {
        if (argc != 10) throw std::invalid_argument("Usage: compare_days TRACE25 TRACE26 TRACE30 OUT T K B SEED OTHER");
        const fs::path out = argv[4];
        const auto t = number(argv[5]), k = number(argv[6]), b = number(argv[7]);
        const auto seed = number(argv[8]), other = number(argv[9]);
        if (!t || t > UINT64_MAX / 1000000 || !k || seed == other) throw std::invalid_argument("Invalid parameters");
        if (!fs::create_directory(out / "scratch")) throw std::runtime_error("Scratch directory already exists");
        const std::array<const char*, 3> paths{argv[1], argv[2], argv[3]};
        auto start = Clock::now();
        intervals(paths, out, t * 1000000, k, b, seed, other);
        auto scanned = Clock::now();
        const auto top = complete(out);
        fs::remove(out / "scratch");
        auto counted = Clock::now();
        characterize(paths, out, top);
        std::cout << "{\"interval_scan\":" << seconds(start, scanned) << ",\"exact_merge\":"
                  << seconds(scanned, counted) << ",\"characterization\":" << seconds(counted, Clock::now()) << "}\n";
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
