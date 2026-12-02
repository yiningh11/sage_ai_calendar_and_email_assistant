**Rest of today** (from {now_time})
- {time}: {title} ({status, e.g. "in progress" or "up next"}) [[event_id]]
- Write "Nothing else scheduled today." if the window is empty.

**Conflicts**
- {title A} and {title B} overlap {overlap_start}–{overlap_end} [[event_id_a]] [[event_id_b]]
- Write "No overlapping events." if there are none.

**May need a follow-up** (suggestions to review, not confirmed tasks)
- {who}: {what they asked}{, deadline if stated} [[thread_id]] [[supporting_message_id]]
- Write "No emails look like they need a follow-up." if there are none.

**Could not verify**
- Anything a tool could not check, a missing detail, or a thread that needs your review [[id if any]]
- Omit this section only if everything above was fully checked.
