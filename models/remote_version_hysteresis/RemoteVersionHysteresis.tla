--------------------------- MODULE RemoteVersionHysteresis ---------------------------
EXTENDS Naturals, Sequences, FiniteSets, TLC

CONSTANT Confirmations

ASSUME Confirmations \in 1..3

Methods == {"primary", "fallback"}
None == "none"
Versions == {None, "v0", "v1"}
EventKinds == {"degraded", "transition", "recovered"}

VARIABLES available, preferred, observations, history, candidate, candidateCount,
          lastCommitCount, artifactVersion, durableEvents, deliveredEvents

vars == <<available, preferred, observations, history, candidate, candidateCount,
          lastCommitCount, artifactVersion, durableEvents, deliveredEvents>>

TypeOK == /\ available \subseteq Methods
          /\ preferred \in Methods
          /\ observations \in [Methods -> Versions]
          /\ history \in [Methods -> SUBSET (Versions \ {None})]
          /\ candidate \in Methods \cup {None}
          /\ candidateCount \in Nat
          /\ lastCommitCount \in Nat
          /\ artifactVersion \in Versions
          /\ durableEvents \subseteq EventKinds
          /\ deliveredEvents \subseteq durableEvents

Init == /\ available = {"primary"}
        /\ preferred = "primary"
        /\ observations = [m \in Methods |-> None]
        /\ history = [m \in Methods |-> {}]
        /\ candidate = None
        /\ candidateCount = 0
        /\ lastCommitCount = 0
        /\ artifactVersion = None
        /\ durableEvents = {}
        /\ deliveredEvents = {}

ObservePreferred(v) ==
    /\ preferred \in available
    /\ observations' = [observations EXCEPT ![preferred] = v]
    /\ history' = [history EXCEPT ![preferred] = history[preferred] \cup {v}]
    /\ candidate' = None
    /\ candidateCount' = 0
    /\ durableEvents' = IF candidate = None THEN durableEvents
                        ELSE durableEvents \cup {"recovered"}
    /\ UNCHANGED <<available, preferred, lastCommitCount, artifactVersion,
                  deliveredEvents>>

ObserveFallback(v) ==
    /\ preferred \notin available
    /\ "fallback" \in available
    /\ LET nextCount == IF candidate # "fallback" THEN 1
                         ELSE IF candidateCount + 1 > Confirmations
                              THEN Confirmations
                              ELSE candidateCount + 1 IN
       /\ observations' = [observations EXCEPT !["fallback"] = v]
       /\ history' = [history EXCEPT !["fallback"] = history["fallback"] \cup {v}]
       /\ candidate' = "fallback"
       /\ candidateCount' = nextCount
       /\ durableEvents' = IF candidate = None
                           THEN durableEvents \cup {"degraded"}
                           ELSE durableEvents
       /\ UNCHANGED <<available, preferred, lastCommitCount, artifactVersion,
                     deliveredEvents>>

CommitFallback ==
    /\ candidate = "fallback"
    /\ candidateCount >= Confirmations
    /\ preferred \notin available
    /\ preferred' = "fallback"
    /\ candidate' = None
    /\ candidateCount' = 0
    /\ lastCommitCount' = candidateCount
    /\ durableEvents' = durableEvents \cup {"transition"}
    /\ UNCHANGED <<available, observations, history, artifactVersion, deliveredEvents>>

Materialize(v) ==
    /\ \E m \in Methods: observations[m] = v
    /\ artifactVersion # v
    /\ artifactVersion' = v
    /\ UNCHANGED <<available, preferred, observations, history, candidate, candidateCount,
                  lastCommitCount, durableEvents, deliveredEvents>>

Deliver ==
    /\ \E event \in durableEvents \ deliveredEvents:
         deliveredEvents' = deliveredEvents \cup {event}
    /\ UNCHANGED <<available, preferred, observations, history, candidate, candidateCount,
                  lastCommitCount, artifactVersion, durableEvents>>

SetAvailability(s) ==
    /\ s \subseteq Methods
    /\ available' = s
    /\ candidate' = IF preferred \in s THEN None ELSE candidate
    /\ candidateCount' = IF preferred \in s THEN 0 ELSE candidateCount
    /\ durableEvents' = IF preferred \in s /\ candidate # None
                        THEN durableEvents \cup {"recovered"}
                        ELSE durableEvents
    /\ UNCHANGED <<preferred, observations, history, lastCommitCount, artifactVersion,
                  deliveredEvents>>

Next == (\E s \in SUBSET Methods: SetAvailability(s))
        \/ (\E v \in Versions \ {None}: ObservePreferred(v))
        \/ (\E v \in Versions \ {None}: ObserveFallback(v))
        \/ CommitFallback
        \/ (\E v \in Versions \ {None}: Materialize(v))
        \/ Deliver

Spec == Init /\ [][Next]_vars

CommittedOnlyAfterConfirmation ==
    preferred = "fallback" => lastCommitCount >= Confirmations

RecoveredPreferredCancelsCandidate ==
    preferred \in available => candidate = None

DurableDelivery == deliveredEvents \subseteq durableEvents

CommittedTransitionHasEvent ==
    preferred = "fallback" => "transition" \in durableEvents

ArtifactIsObserved ==
    artifactVersion = None \/ \E method \in Methods: artifactVersion \in history[method]

=============================================================================
