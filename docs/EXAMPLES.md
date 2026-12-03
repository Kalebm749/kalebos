# Example programs

They ship in the OS (`/usr/lib/kalebos/src/kalebos/examples`). In KalebOS: `examples` lists them, `example <name>` reads one, `try example <name>` copies it to your programs and runs it, `copy example <name>` copies only, `ide example <name>` opens it in the IDE.

| example | what it is | teaches |
|---|---|---|
| `bank_account` | A class with state and rules: a bank account that refuses to overdraw. | classes, var fields, methods that change state, exceptions, try/catch. |
| `binary_search` | Binary search on a sorted list: halve the range each step. O(log n). | loops with var, Option results, a tail-recursive version. |
| `binary_tree` | Binary search tree: insert, search, in-order traversal, height. | recursive data types, pattern matching, foldLeft to build a structure. |
| `calculator` | A calculator that parses text: a recursive-descent parser for + - * / and parentheses. | tokenising, grammar as functions, parsing with (result, remaining) pairs, sealed trait for the syntax tree. |
| `circuit_adder` | A circuit: a half adder built from an XOR gate (sum) and an AND gate (carry). | circuits as programs, In/Out parts, the --> wire, powering a circuit and reading it. |
| `collatz` | The Collatz conjecture: halve if even, triple-plus-one if odd. Does every start reach 1? Nobody knows. | while loops, finding a maximum by a measure (maxBy). |
| `dijkstra` | Dijkstra's shortest paths on a weighted graph (no negative weights). | Map of Maps, minBy, loops with mutable state, relaxing edges. |
| `edit_distance` | Edit distance (Levenshtein) by dynamic programming: fewest single-character edits between two words. | a row-by-row DP table, min of three choices. |
| `event_reactions` | Programs can react to the Stream of events. This one counts notes as you add them (try `note buy milk`). | on(...) handlers, Stream.emit, state in a var. Needs KalebOS (the Stream); run it with `run event_reactions`. |
| `fibonacci` | Fibonacci three ways: naive recursion, memoised with a Map, and iterative. | why naive recursion is slow, passing state, loops. |
| `fizzbuzz` | FizzBuzz: the classic. Teaches: ranges, if/else chains, match. |  |
| `game_of_life` | Conway's Game of Life on a small torus: a glider travelling across the board. | sets of coordinates, for-comprehensions, simulation steps. |
| `gcd_lcm` | Euclid's algorithm for the greatest common divisor, and the least common multiple built on it. | tail recursion, small mathematical functions. |
| `graph_search` | Graphs as adjacency maps: breadth-first search (shortest path by hops) and depth-first search. | Map[String, List[String]], queues as lists, visited sets as lists, recursion. |
| `hanoi` | Towers of Hanoi: move n discs from one peg to another, never a big disc on a small one. | recursion that mirrors the problem. Moves needed: 2^n - 1. |
| `heapsort` | Heap sort with an immutable list used as an array: build a max-heap, then repeatedly take the biggest. | index arithmetic, while loops, updated(i, v), tuples. |
| `hello` | Hello: values, functions, string interpolation, collections. | val, def, s"..." strings, List, map, mkString. |
| `insertion_sort` | Insertion sort: build the sorted list one element at a time. O(n^2), great on small or nearly sorted data. | foldLeft, helper functions. |
| `knapsack` | 0/1 knapsack by dynamic programming: best value that fits a weight limit. | dynamic programming tables as lists, foldLeft over items. |
| `lcs` | Longest common subsequence of two strings, with the subsequence itself recovered. | memoisation through a Map, recursion with tuples as keys. |
| `linked_list` | A singly linked list built from scratch with a sealed trait and case classes. | sealed trait, case class, recursion over a structure, pattern matching. |
| `matrix` | Matrices as lists of rows: transpose, multiply, identity. | nested lists, map over rows and columns, zip. |
| `mergesort` | Merge sort: divide in half, sort each half, merge. O(n log n), stable. | recursion, pattern matching on lists (h :: t), splitAt. |
| `n_queens` | N queens: place n queens on an n x n board so none attack each other. Backtracking search. | recursion with state, exists/forall, building solutions as lists of columns. |
| `palindromes_anagrams` | Palindromes and anagrams: string clean-up and comparison. | filter on characters, reverse, sorted, groupBy. |
| `permutations` | All permutations and combinations of a list, by recursion. | flatMap, for-comprehensions that build lists, backtracking thinking. |
| `primes` | Sieve of Eratosthenes: cross out multiples to leave the primes. | filter, ranges, a classic algorithm in functional style. |
| `priority_queue` | A priority queue as a sorted list of (priority, task): lowest number first. | tuples, sortBy, a small data structure wrapped in a class. |
| `quicksort` | Quicksort: pick a pivot, partition, sort the parts. Average O(n log n). | filter/partition, recursion, concatenation with ++. |
| `roman_numerals` | Convert integers to Roman numerals and back. | folding over a table, greedy algorithms, string building. |
| `shapes` | Polymorphism: different shapes answer the same questions. | traits, inheritance, overriding, a list of mixed objects. |
| `stack_queue` | A stack (last in, first out) and a queue (first in, first out) as immutable case classes. | case class, copy, methods, generics-free data structures. |
| `word_count` | Word frequencies with an immutable Map. | split, Map updates (+), getOrElse, sortBy, string cleanup. |

Every example is run by the test suite, the known ones are checked against their expected answers, and some are also run on the Kaleb-written interpreter ([SELFHOST.md](SELFHOST.md)).
