import subprocess
import os
import logging
import shutil
import time

    
def Start_Application(ApplicationPath):
    command = [ApplicationPath]
    try:
        new_directory = "/opt/tibco/esb/bw/6.10/bin/"
        os.chdir(new_directory)
        result = subprocess.run(command, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        print(f"Started successfully: {ApplicationPath}")
    except subprocess.CalledProcessError as e:
        print(f" Failed Starting Appnode error: {e.stderr}")

if __name__ == "__main__":
    domain = 'BW6-PRD1'
    appspace_1 = 'as-supplychain-msg0 '
    appspace_2 = 'as-supplychain-msg1 '
    appspace_3 = 'as-supplychain-rpi0 '
    
    appnode_1 = 'an-supplychain-msg-drt-tibwapp-p02 '
    appnode_2 = 'an-supplychain-msg1-drt-tibwapp-p02 '
    appnode_3 = 'an-supplychain-rpi-drt-tibwapp-p02 '
    
    application_1 = 'petm-in-sap-freightcost.application '
    application_2 = 'petm-purchase_order-cim-uf-sys.application '
    application_3 = 'petm-shipment_plan-uf-sap.application '
    application_4 = 'petm-shipresult-wms-uf-sys.application ' 
    application_5 = 'petm-booking-uf-aidm-sys.application '
    application_6 = 'petm-mustshipbyalert-uf-aidm-sys.application '
    application_7 = 'petm-postevent-wms-uf-sys.application '
    application_8 = 'petm-subscriber-pordch-sap-sys.application '
    application_9 = 'petm-carrier-uf-wms-sys.application '
    application_10 = 'petm-routeguide-uf-wms-prc.application '
    application_11 = 'petm-shipment_plan-uf-sys.application '
    application_12 = 'petm-purchase_order-uf-aidm-sys.application '
    application_13 = 'petm-booking-uf-api.application '
    application_14 = 'petm-purchase_order-uf-api.application ' 
    application_15 = 'petm-purchase_order-uf-sap-sys.application '
    application_16 = 'petm-shipment_status-uf-sys.application '
    application_17 = 'petm-dcappt-uf-wms-prc.application '
    
    version = "1.0"
    Path = './bwadmin start -d BW6-PRD1 -a '
    Var1 = '-n '
    Var2 = 'application '
    ApplicationPath_1 = Path + appspace_1 + Var1 + appnode_1 + Var2 + application_1 + version
    ApplicationPath_2 = Path + appspace_1 + Var1 + appnode_1 + Var2 + application_2 + version
    ApplicationPath_3 = Path + appspace_1 + Var1 + appnode_1 + Var2 + application_3 + version
    ApplicationPath_4 = Path + appspace_1 + Var1 + appnode_1 + Var2 + application_4 + version
    ApplicationPath_5 = Path + appspace_1 + Var1 + appnode_1 + Var2 + application_5 + version
    ApplicationPath_6 = Path + appspace_1 + Var1 + appnode_1 + Var2 + application_6 + version
    ApplicationPath_7 = Path + appspace_1 + Var1 + appnode_1 + Var2 + application_7 + version
    ApplicationPath_8 = Path + appspace_1 + Var1 + appnode_1 + Var2 + application_8 + version
    ApplicationPath_9 = Path + appspace_2 + Var1 + appnode_2 + Var2 + application_9 + version
    ApplicationPath_10 = Path + appspace_2 + Var1 + appnode_2 + Var2 + application_10 + version
    ApplicationPath_11 = Path + appspace_3 + Var1 + appnode_3 + Var2 + application_11 + version
    ApplicationPath_12 = Path + appspace_3 + Var1 + appnode_3 + Var2 + application_12 + version
    ApplicationPath_13 = Path + appspace_3 + Var1 + appnode_3 + Var2 + application_13 + version
    ApplicationPath_14 = Path + appspace_3 + Var1 + appnode_3 + Var2 + application_14 + version
    ApplicationPath_15 = Path + appspace_3 + Var1 + appnode_3 + Var2 + application_15 + version
    ApplicationPath_16 = Path + appspace_3 + Var1 + appnode_3 + Var2 + application_16 + version
    ApplicationPath_17 = Path + appspace_3 + Var1 + appnode_3 + Var2 + application_17 + version
    
    #Start_Application(ApplicationPath_1)
    Start_Application(ApplicationPath_2)
    Start_Application(ApplicationPath_3)
    Start_Application(ApplicationPath_4)
    Start_Application(ApplicationPath_5)
    Start_Application(ApplicationPath_6)
    Start_Application(ApplicationPath_7)
    #Start_Application(ApplicationPath_8)
    Start_Application(ApplicationPath_9)
    Start_Application(ApplicationPath_10)
    Start_Application(ApplicationPath_11)
    Start_Application(ApplicationPath_12)
    Start_Application(ApplicationPath_13)
    Start_Application(ApplicationPath_14)
    Start_Application(ApplicationPath_15)
    Start_Application(ApplicationPath_16)
    Start_Application(ApplicationPath_17)
