// Host-side integration oracle linked against the actual cuRPQ core library.
// Checks exported PlanIR text, WCOJ orientations and normalized endpoint results.
#include "curpq/automaton.hpp"
#include "curpq/crpq.hpp"
#include "curpq/plan_ir.hpp"
#include "curpq/rpq_cpu.hpp"
#include <iostream>
#include <sstream>
#include <stdexcept>

std::vector<std::string> split(const std::string& s) {
    std::istringstream in(s);
    std::vector<std::string> items;
    std::string item;
    while (std::getline(in,item,',')) items.push_back(item);
    return items;
}

int main(int argc, char** argv) {
    if (argc != 3) return 2;
    try {
        auto graph = curpq::LabeledGraph::load_tsv(argv[1]);
        const auto edges = graph.edges();
        for (const auto& e : edges) graph.add_edge(e.dst,"<~"+e.label+">",e.src);
        const auto plan = curpq::load_plan_ir(argv[2]);
        std::cerr << plan.hash << '\n';
        if (plan.type == "rpq") {
            const auto pairs = curpq::CpuProductGraphEvaluator{}.evaluate(
                graph,curpq::NFA::from_regex(plan.regex),graph.vertices());
            for (const auto& p : pairs) std::cout << p.src << '\t' << p.dst << '\n';
        } else {
            curpq::CrpqQuery query;
            std::vector<std::string> order;
            for (const auto& r : plan.query_rows) {
                if (r[0] == "order") order = split(r.at(1));
                else if (r[0] == "variables") query.variables = split(r.at(1));
                else if (r[0] == "distinct") query.distinct_constraints.push_back({r.at(1),r.at(2)});
                else if (r[0] == "label") query.required_vertex_labels.emplace(r.at(1),r.at(2));
                else if (r[0] == "atom") {
                    const auto& expr = r.at(5);
                    auto wave = curpq::WavePlan::forward(expr);
                    if (r.at(6) == "reverse") wave = curpq::WavePlan::reverse(expr);
                    else if (r.at(6) == "start-middle")
                        wave = curpq::WavePlan::start_in_the_middle(expr,r.at(7),r.at(8));
                    else if (r.at(6) != "forward") throw std::runtime_error("unhandled wave");
                    query.atoms.push_back({r.at(1),r.at(2),r.at(3),r.at(4),expr,wave});
                } else throw std::runtime_error("unhandled record");
            }
            for (const auto& rel : curpq::CrpqPlanner{}.compile(query,order)) {
                const auto d = rel.directions;
                if (plan.materializations.at(rel.result_key) != (d.in && d.out ? "both" : d.out ? "out" : "in"))
                    throw std::runtime_error("index orientation mismatch");
            }
            const auto result = curpq::CpuCrpqExecutor{}.execute(graph,query,order,{});
            if (result.bindings.variables != order) throw std::runtime_error("unexpected binding order");
            for (const auto& row : result.bindings.rows) {
                for (auto v : row) std::cout << v << '\t';
                std::cout << '\n';
            }
        }
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
