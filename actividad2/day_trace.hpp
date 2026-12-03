#pragma once

#include <bit>
#include <cstdint>
#include <fstream>
#include <stdexcept>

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
    uint64_t total = 0;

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
