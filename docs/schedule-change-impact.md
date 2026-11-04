# Appointment changes and retained versions

The app implements document states 04-04-08 and 04-04-09 for existing unstarted
rehab appointments, with a separate follow-up booking after cancellation.

Every task scheduling, rescheduling, personal transfer, cancellation and closure
now appends a private immutable Treatment Booking version. Versions share the
task's existing physical resource occupation; they never create a second capacity
claim. Existing tasks receive an explicitly labelled adopted current plan when
first changed. Earlier Treatment Events remain intact. Successor relationships
derive old booking status without rewriting original time/resource/actor facts.

The impact API binds patient, company, visit, explicit episode association,
source task and order versions, current booking, live arrival credentials,
proposed resources and authorized internal notification recipients. Preview
does not reserve resources. Confirmation repeats the scope, unstarted, current
order, shift, resource and dose checks; stale tokens fail the entire transaction.
Direct legacy reschedule/cancel endpoints require the internal, actor/task/action
bound change context. Actual interrupted/ended/native treatment facts cannot be
changed into an unstarted cancellation, including legacy unstructured orders.

Reschedule preserves the task identifier and adds a new appointment version.
Cancel closes only the selected unstarted task, records an explicit Replan,
MedicalReview or NoFurther destination, and preserves other appointments and
the clinical order. Replan creates a separately identified task and booking
under the same verified patient/visit/episode/order, linked to the original
cancellation through a unique followup key. It cannot be replayed into a second
new appointment. The normal assignment and scheduling policies still apply.

Unused arrival credentials are closed and existing administrative check-ins are
voided with history retained. New appointments require fresh arrival and all
execution checks. Actual clinical signatures, order stopping, completed treatment,
HIS fees and external message delivery remain independently evidenced actions.
Native Patient Appointment bindings require coordinated native appointment/unit
handling and remain explicitly blocked in this new flow until that adapter is
implemented; the UI must never report their successful rescheduling/cancellation.

Schedule Change and Schedule Notice are immutable private records. A staff notice
is an actual item in the current-source task widget and exception history, not an
external-delivery/read acknowledgement. The source task/order/patient ACL is
rechecked on historical reads, including a separately created result task. The
app does not add generic DocPerm or DocShare grants for these records.

All implementation, page loaders, assets, schemas, indexes and installation hooks
belong to rehab. All 57 pages/185 requirements/614 states remain the full project
scope; this change does not establish complete queue, pause/recovery, native
appointment or external integration conformance.
