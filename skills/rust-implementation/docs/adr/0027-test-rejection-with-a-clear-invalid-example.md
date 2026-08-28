# Test rejection with a clear invalid example

Validators, law checkers, and similar functions whose purpose includes rejection
must be tested with one Negative Example containing a clear defect. Ordinary
functions do not inherit this requirement. The extra case demonstrates that the
rejection path is sensitive rather than vacuously accepting every input, but it
does not claim to prove the checker universally correct.

## References

- [NASA software test procedures](https://swehb.nasa.gov/spaces/7150/pages/16449688/SWE-114%2B-%2BSoftware%2BTest%2BProcedures)
- [Mutation testing and real fault detection](https://homes.cs.washington.edu/~mernst/pubs/mutation-effectiveness-fse2014-abstract.html)
