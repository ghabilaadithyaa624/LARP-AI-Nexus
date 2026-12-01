//! Windows single-instance named mutex and Job Object process containment for LARP AI Nexus.
//!
//! Uses direct kernel32 Win32 FFI so compilation remains self-contained without mutating
//! Cargo.lock or requiring network crate resolution.

#[cfg(windows)]
mod imp {
    use std::ffi::c_void;
    use std::ptr::{null, null_mut};

    type Handle = *mut c_void;
    type Dword = u32;
    type Bool = i32;

    const ERROR_ALREADY_EXISTS: Dword = 183;
    const JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS: i32 = 9;
    const JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE: Dword = 0x0000_2000;
    const PROCESS_SET_QUOTA: Dword = 0x0100;
    const PROCESS_TERMINATE: Dword = 0x0001;

    #[repr(C)]
    struct JobObjectBasicLimitInformation {
        per_process_user_time_limit: i64,
        per_job_user_time_limit: i64,
        limit_flags: Dword,
        minimum_working_set_size: usize,
        maximum_working_set_size: usize,
        active_process_limit: Dword,
        affinity: usize,
        priority_class: Dword,
        scheduling_class: Dword,
    }

    #[repr(C)]
    struct IoCounters {
        read_operation_count: u64,
        write_operation_count: u64,
        other_operation_count: u64,
        read_transfer_count: u64,
        write_transfer_count: u64,
        other_transfer_count: u64,
    }

    #[repr(C)]
    struct JobObjectExtendedLimitInformation {
        basic_limit_information: JobObjectBasicLimitInformation,
        io_info: IoCounters,
        process_memory_limit: usize,
        job_memory_limit: usize,
        peak_process_memory_used: usize,
        peak_job_memory_used: usize,
    }

    #[link(name = "kernel32")]
    extern "system" {
        fn CreateMutexW(
            lp_mutex_attributes: *mut c_void,
            b_initial_owner: Bool,
            lp_name: *const u16,
        ) -> Handle;
        fn GetLastError() -> Dword;
        fn CreateJobObjectW(lp_job_attributes: *mut c_void, lp_name: *const u16) -> Handle;
        fn SetInformationJobObject(
            h_job: Handle,
            job_object_information_class: i32,
            lp_job_object_information: *const c_void,
            cb_job_object_information_length: Dword,
        ) -> Bool;
        fn OpenProcess(
            dw_desired_access: Dword,
            b_inherit_handle: Bool,
            dw_process_id: Dword,
        ) -> Handle;
        fn AssignProcessToJobObject(h_job: Handle, h_process: Handle) -> Bool;
        fn CloseHandle(h_object: Handle) -> Bool;
    }

    fn to_wide_null(value: &str) -> Vec<u16> {
        value.encode_utf16().chain(std::iter::once(0)).collect()
    }

    /// Holds a named Windows mutex so only one LARP AI Nexus desktop instance runs concurrently.
    pub struct InstanceLock {
        handle: Handle,
    }

    unsafe impl Send for InstanceLock {}
    unsafe impl Sync for InstanceLock {}

    impl InstanceLock {
        pub fn acquire(name: &str) -> Result<Self, String> {
            let wide = to_wide_null(name);
            let handle = unsafe { CreateMutexW(null_mut(), 1, wide.as_ptr()) };
            if handle.is_null() {
                return Err(format!("CreateMutexW failed for {name}"));
            }
            let err = unsafe { GetLastError() };
            if err == ERROR_ALREADY_EXISTS {
                unsafe { CloseHandle(handle) };
                return Err(format!("Another instance is already holding lock {name}"));
            }
            Ok(Self { handle })
        }
    }

    impl Drop for InstanceLock {
        fn drop(&mut self) {
            if !self.handle.is_null() {
                unsafe {
                    CloseHandle(self.handle);
                }
                self.handle = null_mut();
            }
        }
    }

    /// Windows Job Object configured with KILL_ON_JOB_CLOSE so backend children never orphan.
    pub struct SidecarJob {
        handle: Handle,
    }

    unsafe impl Send for SidecarJob {}
    unsafe impl Sync for SidecarJob {}

    impl SidecarJob {
        pub fn create() -> Result<Self, String> {
            let handle = unsafe { CreateJobObjectW(null_mut(), null()) };
            if handle.is_null() {
                return Err("CreateJobObjectW returned null handle".to_string());
            }
            let mut info: JobObjectExtendedLimitInformation = unsafe { std::mem::zeroed() };
            info.basic_limit_information.limit_flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            let ok = unsafe {
                SetInformationJobObject(
                    handle,
                    JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
                    (&info as *const JobObjectExtendedLimitInformation).cast::<c_void>(),
                    std::mem::size_of::<JobObjectExtendedLimitInformation>() as Dword,
                )
            };
            if ok == 0 {
                unsafe { CloseHandle(handle) };
                return Err("SetInformationJobObject(KILL_ON_JOB_CLOSE) failed".to_string());
            }
            Ok(Self { handle })
        }

        pub fn assign_pid(&self, pid: u32) -> Result<(), String> {
            let proc_handle = unsafe { OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, 0, pid) };
            if proc_handle.is_null() {
                return Err(format!("OpenProcess failed for sidecar pid {pid}"));
            }
            let assigned = unsafe { AssignProcessToJobObject(self.handle, proc_handle) };
            unsafe { CloseHandle(proc_handle) };
            if assigned == 0 {
                return Err(format!("AssignProcessToJobObject failed for pid {pid}"));
            }
            Ok(())
        }
    }

    impl Drop for SidecarJob {
        fn drop(&mut self) {
            if !self.handle.is_null() {
                unsafe {
                    CloseHandle(self.handle);
                }
                self.handle = null_mut();
            }
        }
    }
}

#[cfg(not(windows))]
mod imp {
    pub struct InstanceLock;
    impl InstanceLock {
        pub fn acquire(_name: &str) -> Result<Self, String> {
            Ok(Self)
        }
    }

    pub struct SidecarJob;
    impl SidecarJob {
        pub fn create() -> Result<Self, String> {
            Ok(Self)
        }
        pub fn assign_pid(&self, _pid: u32) -> Result<(), String> {
            Ok(())
        }
    }
}

pub use imp::{InstanceLock, SidecarJob};

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn named_instance_lock_rejects_second_holder_until_dropped() {
        let name = format!("Local\\LarpAiNexusUnitLock_{}", std::process::id());
        let first = InstanceLock::acquire(&name).expect("first lock should succeed");
        let second = InstanceLock::acquire(&name);
        assert!(second.is_err(), "second lock on same name must fail while held");
        drop(first);
        let reacquired = InstanceLock::acquire(&name).expect("lock should succeed after drop");
        drop(reacquired);
    }

    #[test]
    fn job_object_initializes_kill_on_close() {
        let job = SidecarJob::create().expect("SidecarJob::create must succeed on Windows");
        drop(job);
    }
}
