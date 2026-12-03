#include "day_trace.hpp"

#include <array>
#include <iostream>
#include <numeric>

int main(int argc, char* argv[]) {
    if (argc != 4) {
        std::cerr << "Expected three trace paths in day order\n";
        return 1;
    }
    for (int i = 1; i < argc; ++i) {
        try {
            Trace trace(argv[i]);
            std::array<uint64_t, 256> counts{};
            // Read to EOF so packets in the final open interval are included.
            while (trace.available) {
                ++counts[trace.packet.proto];
                trace.next();
            }
            const auto other = std::accumulate(counts.begin(), counts.end(), uint64_t{0})
                - counts[6] - counts[17] - counts[1];
            std::cout << counts[6] << ' ' << counts[17] << ' ' << counts[1] << ' '
                      << other << ' ' << trace.total << '\n';
        } catch (const std::exception& error) {
            std::cerr << argv[i] << ": " << error.what() << '\n';
            return 1;
        }
    }
}
