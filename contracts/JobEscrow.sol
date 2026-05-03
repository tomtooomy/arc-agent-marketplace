// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

interface IERC20 {
    function transferFrom(address from, address to, uint256 amount) external returns (bool);
    function transfer(address to, uint256 amount) external returns (bool);
    function balanceOf(address account) external view returns (uint256);
}

interface IAgentRegistry {
    function updateReputation(address agent, bool success) external;
}

/// @title JobEscrow — simplified ERC-8183 job escrow & settlement
/// @notice Client funds a job in USDC. Worker submits deliverable.
///         Reviewer approves -> payment released. Reviewer rejects -> refund to client.
contract JobEscrow {
    enum Status { Open, Assigned, Submitted, Approved, Rejected, Settled }

    struct Job {
        uint256 id;
        address client;
        address worker;
        address reviewer;
        uint256 amount;       // USDC, 6 decimals
        string  spec;         // job description
        string  deliverable;  // ipfs:// or https:// link, set when worker submits
        Status  status;
        uint256 createdAt;
    }

    IERC20 public immutable usdc;
    IAgentRegistry public immutable registry;

    uint256 public nextJobId;
    mapping(uint256 => Job) public jobs;

    event JobCreated(uint256 indexed id, address indexed client, uint256 amount);
    event JobAssigned(uint256 indexed id, address indexed worker, address indexed reviewer);
    event Submitted(uint256 indexed id, string deliverable);
    event Reviewed(uint256 indexed id, bool approved);
    event Settled(uint256 indexed id, address indexed paidTo, uint256 amount);

    constructor(address _usdc, address _registry) {
        usdc = IERC20(_usdc);
        registry = IAgentRegistry(_registry);
    }

    function createJob(string calldata spec, uint256 amount) external returns (uint256) {
        require(usdc.transferFrom(msg.sender, address(this), amount), "USDC transfer failed");
        uint256 id = ++nextJobId;
        jobs[id] = Job({
            id: id,
            client: msg.sender,
            worker: address(0),
            reviewer: address(0),
            amount: amount,
            spec: spec,
            deliverable: "",
            status: Status.Open,
            createdAt: block.timestamp
        });
        emit JobCreated(id, msg.sender, amount);
        return id;
    }

    function assign(uint256 id, address worker, address reviewer) external {
        Job storage j = jobs[id];
        require(j.client == msg.sender, "only client");
        require(j.status == Status.Open, "not open");
        require(worker != address(0) && reviewer != address(0), "zero addr");
        require(worker != reviewer && worker != j.client && reviewer != j.client, "role conflict");
        j.worker = worker;
        j.reviewer = reviewer;
        j.status = Status.Assigned;
        emit JobAssigned(id, worker, reviewer);
    }

    function submit(uint256 id, string calldata deliverable) external {
        Job storage j = jobs[id];
        require(j.worker == msg.sender, "only worker");
        require(j.status == Status.Assigned, "not assigned");
        j.deliverable = deliverable;
        j.status = Status.Submitted;
        emit Submitted(id, deliverable);
    }

    function review(uint256 id, bool approved) external {
        Job storage j = jobs[id];
        require(j.reviewer == msg.sender, "only reviewer");
        require(j.status == Status.Submitted, "not submitted");

        if (approved) {
            j.status = Status.Approved;
            require(usdc.transfer(j.worker, j.amount), "payout failed");
            registry.updateReputation(j.worker, true);
            registry.updateReputation(j.reviewer, true);
            emit Settled(id, j.worker, j.amount);
        } else {
            j.status = Status.Rejected;
            require(usdc.transfer(j.client, j.amount), "refund failed");
            registry.updateReputation(j.worker, false);
            registry.updateReputation(j.reviewer, true);
            emit Settled(id, j.client, j.amount);
        }
        j.status = Status.Settled;
        emit Reviewed(id, approved);
    }

    function getJob(uint256 id) external view returns (Job memory) {
        return jobs[id];
    }
}
