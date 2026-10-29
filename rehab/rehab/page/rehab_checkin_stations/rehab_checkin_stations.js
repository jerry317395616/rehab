frappe.pages['rehab-checkin-stations'].on_page_load=wrapper=>{wrapper.station_ready=frappe.require('/assets/rehab/js/checkin_stations.js?v=0.98.0').then(()=>{wrapper.checkin_stations=new window.RehabCheckinStations(wrapper);});};
frappe.pages['rehab-checkin-stations'].on_page_show=async wrapper=>{await wrapper.station_ready;await wrapper.checkin_stations.show();};
frappe.pages['rehab-checkin-stations'].on_page_hide=wrapper=>wrapper.checkin_stations?.hide();
