import subprocess
import os
import logging
import shutil

def run_backup():
    new_directory = "/opt/tibco/esb/bw/6.6/bin/"
    command = "./bwadmin backup -s /opt/tibco/tmp/BackupDomain/bwmetaspace_6_6.cmd domain BW6-QA1"
    try:
        os.chdir(new_directory)
        print(f"Changed directory to {new_directory}")
        result = subprocess.run(command, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        print("STDOUT:")
        print(result.stdout)
        print("STDERR:")
        print(result.stderr)
        
    except FileNotFoundError:
        print(f"The directory {new_directory} does not exist")
    except PermissionError:
        print(f"Permission denied to change to the directory {new_directory}")
    except Exception as e:
        print(f"An error occurred: {e}")
        
def run_delete():
    new_directory = "/opt/tibco/esb/bw/6.6/bin/"
    #command = "./bwadmin delete -force domain BW6-QA1"
    try:
        os.chdir(new_directory)
        print(f"Changed directory to {new_directory}")
        result = subprocess.run(command, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        print("STDOUT:")
        print(result.stdout)
        print("STDERR:")
        print(result.stderr)
        
    except FileNotFoundError:
        print(f"The directory {new_directory} does not exist")
    except PermissionError:
        print(f"Permission denied to change to the directory {new_directory}")
    except Exception as e:
        print(f"An error occurred: {e}")        

if __name__ == "__main__":
    run_backup()
   # run_delete()
   
    