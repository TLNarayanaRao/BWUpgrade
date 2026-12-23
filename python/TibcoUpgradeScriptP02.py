import subprocess
import os
import logging
import shutil
import time


def uninstall_plugin(uninstaller_path):
    command = [uninstaller_path]
    try:
        result = subprocess.run(command, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        print(f"Uninstallation successful: {uninstaller_path}")
    except subprocess.CalledProcessError as e:
        print(f"Uninstallation error: {e.stderr}")


def copy_bwagent_json(src_dir, dest_dir):
    try:
        if not os.path.exists(dest_dir):
            os.makedirs(dest_dir)
            print(f"Created destination directory: {dest_dir}")
        for item in os.listdir(src_dir):
            src_path = os.path.join(src_dir, item)
            dest_path = os.path.join(dest_dir, item)
            if os.path.isfile(src_path) and item.endswith('.json'):
                shutil.copy2(src_path, dest_path)
                print(f"Copied {src_path} to {dest_path}")
        print("Josn file copied successfully.")
    except Exception as e:
        print(f"An error occurred: {e}")


def install_ems_driver():
    command = "./bwinstall ems-driver -Dzip.location.esc=/opt/tibco/tmp/installs/bw6_10/dependencies/JMS/"
    try:
        new_directory = "/opt/tibco/esb/bw/6.10/bin/"
        os.chdir(new_directory)
        result = subprocess.run(command, shell=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        print("Ems driver command executed successfully.")
        print("Output:\n", result.stdout.decode('utf-8'))
    except subprocess.CalledProcessError as e:
        print("Error executing command.")
        print("Return code:", e.returncode)
        print("Output:\n", e.output.decode('utf-8'))
        print("Error output:\n", e.stderr.decode('utf-8'))


def install_oracle_driver():
    command = "./bwinstall oracle-driver"
    try:
        new_directory = "/opt/tibco/esb/bw/6.10/bin/"
        os.chdir(new_directory)
        result = subprocess.run(command, shell=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        print("Oracle driver command executed successfully.")
        print("Output:\n", result.stdout.decode('utf-8'))
    except subprocess.CalledProcessError as e:
        print("Error executing command.")
        print("Return code:", e.returncode)
        print("Output:\n", e.output.decode('utf-8'))
        print("Error output:\n", e.stderr.decode('utf-8'))


def execute_agent_command():
    new_directory = "/opt/tibco/esb/bw/6.10/bin/"
    command_agent_json = ['./bwadmin config  -cf  /opt/tibco/esb/bw/6.10/config/bwagent_db.json agent ']
    try:
        new_directory = "/opt/tibco/esb/bw/6.10/bin/"
        os.chdir(new_directory)
        result = subprocess.run(command_agent_json, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        print("command_agent_json executed successfully.")
        print("Output:")
        print(result.stdout.decode())
    except subprocess.CalledProcessError as e:
        print("Error occurred while executing command_agent_json.")
        print("Error message:")
        print(e.stderr.decode())


def run_installer(installer_path):
    try:
        command = [installer_path]
        subprocess.run(command, shell=True, check=True)
        print(f"Installation successful for response file: {installer_path}")
    except subprocess.CalledProcessError as e:
        print(f"An error occurred during installation: {e}")


def move_directory():
    source = '/opt/tibco/esb/bw/6.6'
    destination = '/opt/tibco/esb/bw/6.6_backup'

    try:
        if not os.path.exists(source):
            print(f"Source directory {source} does not exist.")
            return
        shutil.move(source, destination)
        print(f"Directory {source} moved successfully to {destination}")
    except FileNotFoundError:
        print(f"Source directory {source} not found.")
    except PermissionError:
        print(f"Permission denied. Unable to move directory to {destination}.")
    except Exception as e:
        print(f"An error occurred: {e}")


def copy_jars(src_dir, dest_dir):
    try:
        if not os.path.exists(dest_dir):
            os.makedirs(dest_dir)
            print(f"Created destination directory: {dest_dir}")
        for item in os.listdir(src_dir):
            src_path = os.path.join(src_dir, item)
            dest_path = os.path.join(dest_dir, item)
            if os.path.isfile(src_path) and item.endswith('.jar'):
                shutil.copy2(src_path, dest_path)
                print(f"Copied {src_path} to {dest_path}")
        print("All JAR files copied successfully.")
    except Exception as e:
        print(f"An error occurred: {e}")


if __name__ == "__main__":
    start_time = time.time()
    bw_path = "/opt/tibco/tmp/installs/bw6_10/bw/"
    amqp_path = "/opt/tibco/tmp/installs/bw6_10/amqp/"
    bw_hotfix = "/opt/tibco/tmp/installs/bw6_10/bw_hotfix/TIB_BW_6.10.0_HF-001/"
    gcp_path = "/opt/tibco/tmp/installs/bw6_10/gcp/"
    sap_path = "/opt/tibco/tmp/installs/bw6_10/sap/"
    #sap_hotfix = "/opt/tibco/tmp/installs/bw6_10/sap_hotfix/"    
    universal_installer = "TIBCOUniversalInstaller-lnx-x86-64.bin -silent -V responseFile="
    silent_file = "SilentFile.silent"
    sap_silent_file = "SapSilentFile.silent"
    installer_path_bw = bw_path + universal_installer+ bw_path + silent_file
    installer_path_gcp = gcp_path + universal_installer+gcp_path + silent_file
    installer_path_amqp = amqp_path + universal_installer+amqp_path + silent_file
    installer_path_sap = sap_path + universal_installer+sap_path + sap_silent_file
    installer_path_bw_hotfix  = bw_hotfix + universal_installer+bw_hotfix + silent_file
    #installer_path_sap_hotfix = sap_hotfix + universal_installer+sap_hotfix + silent_file  
    run_installer(installer_path_bw)
    print("Installation successful for Business Work")
    run_installer(installer_path_gcp)
    print("Installation successful for gcp plugin")
    run_installer(installer_path_amqp)
    print("Installation successful for amqp plugin")
    run_installer(installer_path_sap)
    print("Installation successful for sap plugin")
    run_installer(installer_path_bw_hotfix)
    print("Installation successful for bw_hotfix")
    #run_installer(installer_path_sap_hotfix)
    #print("Installation successful for sap_hotfix plugin")
    source_directory_agent_file = '/opt/tibco/tmp/installs/bw6_10/bwagentfile/'
    destination_directory_agent_file = '/opt/tibco/esb/bw/6.10/config/'
    copy_bwagent_json(source_directory_agent_file, destination_directory_agent_file)
    execute_agent_command()
    source_directory_oracle_jar = '/opt/tibco/tmp/installs/bw6_10/dependencies/oraclejar/'
    destination_directory_oracle_jar = '/opt/tibco/esb/bw/6.10/config/drivers/shells/jdbc.oracle.runtime/runtime/plugins/com.tibco.bw.jdbc.datasourcefactory.oracle/lib/'
    copy_jars(source_directory_oracle_jar, destination_directory_oracle_jar)
    install_ems_driver()
    install_oracle_driver()
    move_directory()
    source_directory_jars = '/opt/tibco/tmp/installs/bw6_10/Customjars/'
    destination_directory_jars = '/opt/tibco/esb/bw/6.10/system/shared'
    copy_jars(source_directory_jars, destination_directory_jars)
    end_time = time.time()
    time_taken = end_time - start_time
    print(time_taken)
