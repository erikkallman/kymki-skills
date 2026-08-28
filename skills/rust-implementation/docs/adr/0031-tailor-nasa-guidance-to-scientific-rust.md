# Tailor NASA guidance to scientific Rust

The Shared Rules adopt NASA's intent: simple control flow, small scopes, clear
termination, validated inputs, warning-free builds, and automated analysis.
They do not copy C-specific Power of Ten restrictions such as banning dynamic
allocation or recursion, limiting every function to 60 lines, or requiring an
average number of assertions. Tailoring loses a simple numeric checklist but
keeps each restriction connected to a risk in scientific Rust.

## References

- [NASA coding standards guidance](https://swehb.nasa.gov/spaces/7150/pages/16450283/SWE-061%2B-%2BCoding%2BStandards)
- [The Power of Ten — Rules for Developing Safety Critical Code](https://spinroot.com/gerard/pdf/Power_of_Ten.pdf)
