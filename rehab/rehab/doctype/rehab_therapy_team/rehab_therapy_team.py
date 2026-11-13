from rehab.planning_masters import PlanningMaster


class RehabTherapyTeam(PlanningMaster):
    def on_update(self):
        # Configuration changes never return or reassign clinical dispatches.
        pass
